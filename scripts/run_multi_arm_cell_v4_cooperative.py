"""Matched fixed and R3-held gear carriers, nominal and half-pitch locator settings."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
from pathlib import Path
import platform

import cv2
import mujoco
import numpy as np

import run_multi_arm_cell_v4_gears as fixed
from yolo_conveyor.multi_arm_cell.motion import MotionFault
from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.recipes import RECIPES
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.cooperative import CooperativeCell, CooperativeTrial, SEAT, score_pair
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate, photograph, save


def design(start, repeats):
    return [dict(**case, mode=mode) for case in fixed.design(start, repeats)
            for mode in ("fixed", "held")]


def simulate(job):
    root, case, images = job
    root = root / case["mode"]
    recipe = RECIPES[case["recipe"]]
    spec = Spec(recipe.name, case["face"])
    suffix = "half" if case["wrong_phase"] else "nominal"
    path = root / f"{case['seed']}-{recipe.name}-{suffix}"
    if case["mode"] == "fixed":
        return fixed.simulate((root, case, images))
    path.mkdir()
    checks, events = {}, []
    with CooperativeCell(ASSETS, [spec], case["seed"], half_pitch=case["wrong_phase"]) as cell:
        # Exclude only the final new free joint when comparing shared initial states.
        assert cell.free_joints[-1] == cell.model.nq - 7
        shared = hashlib.sha256()
        for arr in (cell.data.qpos[:-7], cell.data.qvel[:-6], cell.data.ctrl):
            shared.update(arr.tobytes())
        initial_carrier = cell.data.qpos[-7:].tolist()

        def snapshot(label):
            if label in ("presented", "B_insert", "B_release", "B_retreat_held", "parked", "seated"):
                checks[label] = score_pair(cell, recipe)
                if images:
                    photograph(cell, path / f"{label}.png", SEAT - [0, 0, .012])
            else:
                checks[label] = evaluate(cell)

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))
            if event == "stage" and fields["stage"] in ("B_insert", "B_release", "B_retreat_held"):
                snapshot(fields["stage"])

        trial = CooperativeTrial(cell, record, snapshot, recipe.name)
        reason = None
        try:
            outcome = trial.assemble()
        except (MotionFault, Uncertain) as exc:
            outcome = "STOP" if isinstance(exc, MotionFault) else "REJECT"
            reason = str(exc)
            record(outcome, reason=reason, notes=getattr(exc, "__notes__", []))
        score = score_pair(cell, recipe)
        prepared = all(k in checks and accepted(checks[k]) for k in ("finish", "indexed"))
        release = "B_release" in checks
        held = all(checks.get(k, {}).get("carrier_held", False) for k in ("presented", "B_insert"))
        installed = (outcome == "SEATED" and prepared and held and release
                     and checks["B_release"]["carrier_held"]
                     and all(checks[k]["assembled"] for k in ("parked", "seated")))
        retreated = (outcome == "BLOCKED" and prepared and held and not release
                     and "B_retreat_held" in checks and score["carrier_held"]
                     and score["retained"] and score["depth_mm"] < 0)
        row = dict(**case, initial=shared.hexdigest(), carrier_initial=initial_carrier,
                   xml=hashlib.sha256(cell.xml.encode()).hexdigest(),
                   outcome=outcome, reason=reason, sim_s=round(cell.data.time, 6),
                   indexes=sum(e["event"] == "index" for e in events),
                   pin_contact=any(e["event"] == "locator_contact" for e in events),
                   collision=any(e["event"] == "collision" for e in events),
                   peak_n=next((e["peak_n"] for e in events if "peak_n" in e), None),
                   peak_nm=next((e["peak_nm"] for e in events if "peak_nm" in e), None),
                   r3_peak_n=trial.peak_n, r3_peak_nm=trial.peak_nm, r3_streak=trial.longest,
                   prepared=prepared, release_command=release, installed=installed,
                   retreated=bool(retreated), **score)
        save(path / "events.json", events)
        save(path / "checks.json", checks)
        save(path / "summary.json", row)
        return row


def fingerprint():
    script = Path(__file__).resolve()
    return {**fixed.fingerprint(), script.relative_to(Path.cwd()).as_posix():
            hashlib.sha256(script.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=10201)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if min(args.repeats, args.workers) < 1 or args.start < 0:
        parser.error("invalid parameters")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    for mode in ("fixed", "held"):
        (root / mode).mkdir()
    frozen = fingerprint()
    cases = design(args.start, args.repeats)
    save(root / "plan.json", dict(cases=cases, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  nominal="prepared and released, verified seated twice; held requires R3 support",
                                  fault="withdraw with gear, no release, negative depth, R3 retains carrier if used"))
    rows, initial = [], {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(simulate, [(root, c, c["seed"] < args.start + 4) for c in cases]):
            if initial.setdefault(row["seed"], row["initial"]) != row["initial"]:
                raise RuntimeError("unpaired shared initial state")
            rows.append(row)
            print(row["seed"], row["mode"], row["wrong_phase"], row["outcome"],
                  row["installed"], row["retreated"], row["reason"], flush=True)
    if fingerprint() != frozen:
        raise RuntimeError("source or asset drift")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    main()
