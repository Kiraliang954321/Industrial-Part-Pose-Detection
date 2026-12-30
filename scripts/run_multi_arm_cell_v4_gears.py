"""Paired R2 indexed gear insertions: fixed B, nominal and half-pitch jigs."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
from pathlib import Path
import platform
import sys

import cv2
import mujoco
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.motion import MotionFault
from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v2.recipes import RECIPES
from yolo_conveyor.multi_arm_cell.v4.gears import GearCell, GearTrial, score_gear, SITE
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate, photograph, save, sources


def design(start, count):
    for i in range(count * 4):
        for fault in (False, True):
            yield dict(seed=start + i, face="back" if i % 2 else "front",
                       recipe="gear_l" if i % 4 >= 2 else "gear", wrong_phase=fault)


def simulate(job):
    root, case, image = job
    path = root / f"{case['seed']}-{case['recipe']}-{'half' if case['wrong_phase'] else 'nominal'}"
    path.mkdir()
    events, checks = [], {}
    recipe = RECIPES[case["recipe"]]
    with GearCell(ASSETS, [Spec(recipe.name, case["face"])], case["seed"],
                  half_pitch=case["wrong_phase"]) as cell:
        initial = hashlib.sha256()
        for arr in (cell.data.qpos, cell.data.qvel, cell.data.ctrl):
            initial.update(arr.tobytes())

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))
            if event == "stage" and fields["stage"] in ("B_insert", "B_release", "B_retreat_held"):
                checks[fields["stage"]] = score_gear(cell, recipe)
            if image and event == "stage" and fields["stage"] in ("B_insert", "B_release", "B_retreat_held"):
                photograph(cell, path / (fields["stage"] + ".png"), [*SITE.xy, SITE.z + .010])

        def snapshot(label):
            checks[label] = score_gear(cell, recipe) if label in ("parked", "seated") else evaluate(cell)

        trial = GearTrial(cell, record, snapshot, recipe.name)
        reason = None
        try:
            outcome = trial.assemble()
        except (Uncertain, MotionFault) as exc:
            outcome = "REJECT" if isinstance(exc, Uncertain) else "STOP"
            reason = str(exc)
            record(outcome, reason=reason, notes=getattr(exc, "__notes__", []))
        score = score_gear(cell, recipe)
        if image and cell.renderer is not None:
            photograph(cell, path / "end.png", [*SITE.xy, SITE.z + .010])
            if not cv2.imwrite(str(path / "top.png"), cell.capture("B")):
                raise OSError(path)
        prepare = all(k in checks and accepted(checks[k]) for k in ("finish", "indexed"))
        release = any(e.get("stage") == "B_release" for e in events)
        installed = (outcome == "SEATED" and prepare and release and
                     all(checks[k]["assembled"] for k in ("parked", "seated")))
        retreated = (outcome == "BLOCKED" and not release and score["retained"] and
                     score["depth_mm"] < 0 and any(e.get("stage") == "B_retreat_held" for e in events))
        row = dict(**case, initial=initial.hexdigest(), xml=hashlib.sha256(cell.xml.encode()).hexdigest(),
                   outcome=outcome, reason=reason, sim_s=round(cell.data.time, 6),
                   indexes=sum(e["event"] == "index" for e in events),
                   phases_c=[e["degrees"] for e in events if e.get("zone") == "C" and e["event"] == "phase"],
                   pin_contact=any(e["event"] == "locator_contact" for e in events),
                   finish_s=next((e["s"] for e in events if e.get("phase") == "finish"), None),
                   collision=any(e["event"] == "collision" for e in events),
                   peak_n=next((e["peak_n"] for e in events if "peak_n" in e), None),
                   peak_nm=next((e["peak_nm"] for e in events if "peak_nm" in e), None),
                   prepared=prepare, release_command=release, installed=installed,
                   retreated=retreated, **score)
        save(path / "events.json", events)
        save(path / "checks.json", checks)
        save(path / "summary.json", row)
        return row


def fingerprint():
    script = Path(__file__)
    return {**sources(), script.relative_to(Path.cwd()).as_posix(): hashlib.sha256(script.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=10101)
    parser.add_argument("--repeats", type=int, default=6)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if min(args.repeats, args.workers) < 1 or args.start < 0:
        parser.error("invalid parameters")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    frozen = fingerprint()
    cases = list(design(args.start, args.repeats))
    save(root / "plan.json", dict(cases=cases, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  nominal="prepared, release and seated twice",
                                  fault="half tooth pitch, held retreat without release and negative depth"))
    jobs = [(root, c, c["seed"] < args.start + 4) for c in cases]
    rows, initial = [], {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(simulate, jobs):
            if initial.setdefault(r["seed"], r["initial"]) != r["initial"]:
                raise RuntimeError("unpaired state")
            rows.append(r)
            print(r["seed"], r["recipe"], r["wrong_phase"], r["outcome"], r["reason"], flush=True)
    if fingerprint() != frozen:
        raise RuntimeError("source or asset drift")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    main()
