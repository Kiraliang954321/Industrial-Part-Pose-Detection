"""Compare original and stereo-verified B on matched single-part worlds."""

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
from yolo_conveyor.multi_arm_cell.v4.handover import MEET, Trial
from yolo_conveyor.multi_arm_cell.v4.optics import StereoCell, StereoTrial
from yolo_conveyor.multi_arm_cell.v4.sensitivity import SupplyFault, key
from yolo_conveyor.multi_arm_cell.v4.study import (
    ASSETS, LIMIT_DEG, LIMIT_MM, accepted, cases, evaluate, save, sources,
)


def design(start, repeats):
    for job in cases(start, repeats):
        if job["policy"] == "B":
            for fault, mm in [("none", 0), *(("y", m) for m in (-5, -3, 3, 5)), ("invert", 0)]:
                for mode in ("original", "stereo"):
                    yield dict(**job, mode=mode, fault=fault, mm=mm)


def run(job):
    root, case = job
    path = root / (key(case) + "-" + case["mode"])
    path.mkdir()
    events, checks = [], {}
    with StereoCell(ASSETS, [Spec(case["recipe"], case["face"])], case["seed"]) as cell:
        digest = hashlib.sha256(cell.xml.encode())
        for arr in (cell.data.qpos, cell.data.qvel, cell.data.ctrl):
            digest.update(arr.tobytes())

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))

        def snapshot(label):
            checks[label] = evaluate(cell)

        controller = StereoTrial if case["mode"] == "stereo" else Trial
        trial = controller(cell, record, snapshot)
        trial.vision = SupplyFault(cell, case["fault"], case["mm"], record)
        reason = None
        try:
            trial.execute(case["policy"])
            status = "PASS" if accepted(checks["finish"]) else "OUT_OF_TOLERANCE"
        except (Uncertain, MotionFault) as exc:
            status = "REJECT" if isinstance(exc, Uncertain) else "STOP"
            reason = str(exc)
            record(status, reason=reason, notes=getattr(exc, "__notes__", []))
        snapshot("end")

        def offset(label):
            if label in checks:
                return float(checks[label]["center_mm"][1] - 1000 * MEET[1])

        stages = [e["stage"] for e in events if e["event"] == "stage"]
        row = dict(**case, world=digest.hexdigest(), result=status, reason=reason,
                   sim_s=round(cell.data.time, 6), last_stage=stages[-1] if stages else None,
                   donor_y_mm=offset("donor"), verified_y_mm=offset("verified"),
                   adjusted="recenter" in stages, shared="shared" in checks,
                   released="air_release" in stages, independent="clear" in checks,
                   collision=any(e["event"] == "collision" for e in events), **checks["end"])
        for name, obj in (("events", events), ("checks", checks), ("summary", row)):
            save(path / (name + ".json"), obj)
        return row


def freeze():
    entry = Path(__file__).relative_to(Path.cwd())
    return {**sources(), entry.as_posix(): hashlib.sha256(entry.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--start", type=int, default=9901)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.start < 0 or min(args.repeats, args.workers) < 1:
        parser.error("invalid parameters")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    plan, frozen = list(design(args.start, args.repeats)), freeze()
    save(root / "plan.json", dict(cases=plan, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  max_error_mm=LIMIT_MM, max_angle_deg=LIMIT_DEG,
                                  injection="fixed B, supply observations only, three frames"))
    worlds, rows = {}, []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(run, [(root, c) for c in plan]):
            if worlds.setdefault(row["seed"], row["world"]) != row["world"]:
                raise RuntimeError("initial state mismatch")
            rows.append(row)
            print(key(row), row["mode"], row["result"], row["reason"], flush=True)
    if frozen != freeze():
        raise RuntimeError("source or asset drift")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    main()
