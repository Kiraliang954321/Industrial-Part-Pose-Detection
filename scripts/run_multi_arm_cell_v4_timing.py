"""Compare fixed, fixed with delay, suspended, and early empty approach."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
from pathlib import Path
import platform

import cv2
import mujoco
import numpy as np

import run_multi_arm_cell_v4_cooperative as baseline
from yolo_conveyor.multi_arm_cell.motion import MotionFault
from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.recipes import RECIPES
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.cooperative import CooperativeCell, score_pair
from yolo_conveyor.multi_arm_cell.v4.gears import GearCell, score_gear
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate, save
from yolo_conveyor.multi_arm_cell.v4.timing import EarlyTrial, WAIT_S, WaitTrial


def design(start, repeats):
    for case in baseline.fixed.design(start, repeats):
        modes = ("held", "early") if case["wrong_phase"] else ("fixed", "wait", "held", "early")
        for mode in modes:
            yield dict(**case, mode=mode)


def simulate(job):
    root, case = job
    mode = case["mode"]
    if mode in ("fixed", "held"):
        return baseline.simulate((root, case, False))
    scene, controller, score = {
        "wait": (GearCell, WaitTrial, score_gear),
        "early": (CooperativeCell, EarlyTrial, score_pair),
    }[mode]
    early = mode == "early"
    recipe = RECIPES[case["recipe"]]
    spec = Spec(recipe.name, case["face"])
    suffix = "half" if case["wrong_phase"] else "nominal"
    path = root / mode / f"{case['seed']}-{recipe.name}-{suffix}"
    path.mkdir()
    events, checks = [], {}
    with scene(ASSETS, [spec], case["seed"], half_pitch=case["wrong_phase"]) as cell:
        initial = hashlib.sha256()
        if early and cell.free_joints[-1] != cell.model.nq - 7:
            raise RuntimeError("unexpected carrier joint layout")
        for arr in (cell.data.qpos[:-7] if early else cell.data.qpos,
                    cell.data.qvel[:-6] if early else cell.data.qvel, cell.data.ctrl):
            initial.update(arr.tobytes())
        carrier = cell.data.qpos[-7:].tolist() if early else None

        def snapshot(label):
            checks[label] = (score(cell, recipe) if label in ("presented", "parked", "seated")
                             else evaluate(cell))

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))
            if event == "stage" and fields["stage"] in ("B_insert", "B_release", "B_retreat_held"):
                checks[fields["stage"]] = score(cell, recipe)

        trial = controller(cell, record, snapshot, recipe.name)
        reason = None
        try:
            outcome = trial.assemble()
        except (MotionFault, Uncertain) as exc:
            outcome = "STOP" if isinstance(exc, MotionFault) else "REJECT"
            reason = str(exc)
            record(outcome, reason=reason, notes=getattr(exc, "__notes__", []))
        final = score(cell, recipe)
        prepared = all(k in checks and accepted(checks[k]) for k in ("finish", "indexed"))
        release = "B_release" in checks
        held = not early or all(checks.get(k, {}).get("carrier_held") for k in ("presented", "B_insert"))
        installed = (outcome == "SEATED" and prepared and held and release
                     and (not early or checks["B_release"]["carrier_held"])
                     and all(checks[k]["assembled"] for k in ("parked", "seated")))
        retreated = (outcome == "BLOCKED" and prepared and held and not release
                     and "B_retreat_held" in checks and (not early or final["carrier_held"])
                     and final["retained"] and final["depth_mm"] < 0)
        row = dict(**case, initial=initial.hexdigest(), carrier_initial=carrier,
                   xml=hashlib.sha256(cell.xml.encode()).hexdigest(),
                   outcome=outcome, reason=reason, sim_s=round(cell.data.time, 6),
                   indexes=sum(e["event"] == "index" for e in events),
                   pin_contact=any(e["event"] == "locator_contact" for e in events),
                   collision=any(e["event"] == "collision" for e in events),
                   r3_peak_n=trial.peak_n if early else None, r3_streak=trial.longest if early else None,
                   r3_peak_nm=trial.peak_nm if early else None,
                   prepared=prepared, release_command=release, installed=bool(installed),
                   retreated=bool(retreated), **final)
        save(path / "events.json", events)
        save(path / "checks.json", checks)
        save(path / "summary.json", row)
        return row


def fingerprint():
    script = Path(__file__).resolve()
    return {**baseline.fingerprint(), script.relative_to(Path.cwd()).as_posix():
            hashlib.sha256(script.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=10401)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.start < 0 or min(args.repeats, args.workers) < 1:
        parser.error("invalid parameters")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    cases = list(design(args.start, args.repeats))
    for mode in {case["mode"] for case in cases}:
        (root / mode).mkdir()
    frozen = fingerprint()
    save(root / "plan.json", dict(cases=cases, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  wait_s=WAIT_S, nominal="installed; paired time and final radial_mm",
                                  fault="pin contact and retained retreat without release"))
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(simulate, [(root, case) for case in cases]):
            rows.append(row)
            print(row["seed"], row["mode"], row["wrong_phase"], row["outcome"],
                  row["sim_s"], row["reason"], flush=True)
    save(root / "results.json", rows)
    if frozen != fingerprint():
        raise RuntimeError("input drift")
    initial = {}
    for row in rows:
        if initial.setdefault(row["seed"], row["initial"]) != row["initial"]:
            raise RuntimeError("shared initial state mismatch")
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    main()
