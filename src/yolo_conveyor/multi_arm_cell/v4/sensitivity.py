"""Paired fault injection at the supply RGB output. No changes to the frozen controller."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
import hashlib
from pathlib import Path
import platform

import cv2
import mujoco
import numpy as np

from ..motion import MotionFault
from ..observation import Uncertain
from ..v2.perception import Vision
from ..v2.scene import Spec
from ..v3.scene import Cell
from .handover import MEET, Trial
from .study import ASSETS, LIMIT_DEG, LIMIT_MM, accepted, cases, evaluate, save, sources


def design(start, repeats):
    for spec in cases(start, repeats):
        if spec["policy"] == "B":
            yield dict(**spec, fault="none", mm=0)
            for axis in ("x", "y"):
                for mm in (-5, -3, -1, 1, 3, 5):
                    yield dict(**spec, fault=axis, mm=mm)
        elif spec["policy"] == "C":
            for fault in ("none", "invert"):
                yield dict(**spec, fault=fault, mm=0)


def perturb(pose, fault, mm):
    if fault == "none" or not pose.pickable or pose.face not in ("front", "back"):
        return pose
    if fault == "invert":
        face = "back" if pose.face == "front" else "front"
        return replace(pose, face=face, axis=tuple(-x for x in pose.axis), tooth_phase_rad=None)
    xyz = list(pose.xyz)
    xyz[("x", "y").index(fault)] += mm / 1000
    return replace(pose, xyz=tuple(xyz))


class SupplyFault(Vision):
    def __init__(self, cell, fault, mm, record):
        super().__init__(cell.capture, cell.calibration)
        self.fault, self.mm, self.record = fault, mm, record

    def scan(self):
        raw = super().scan()
        self.record("raw", poses=[asdict(p) for p in raw])
        return [perturb(p, self.fault, self.mm) for p in raw]


def key(case):
    return f"{case['seed']}-{case['policy']}-{case['fault']}{case['mm']:+d}"


def run_one(job):
    root, case = job
    path = root / key(case)
    path.mkdir()
    events, checks = [], {}
    with Cell(ASSETS, [Spec(case["recipe"], case["face"])], case["seed"]) as cell:
        digest = hashlib.sha256(cell.xml.encode())
        for arr in (cell.data.qpos, cell.data.qvel, cell.data.ctrl):
            digest.update(arr.tobytes())

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))

        def snapshot(label):
            checks[label] = evaluate(cell)

        trial = Trial(cell, record, snapshot)
        trial.vision = SupplyFault(cell, case["fault"], case["mm"], record)
        reason = None
        try:
            trial.execute(case["policy"])
            status = "PASS" if accepted(checks["finish"]) else "OUT_OF_TOLERANCE"
        except (MotionFault, Uncertain) as exc:
            status = "STOP" if isinstance(exc, MotionFault) else "REJECT"
            reason = str(exc)
            record(status, reason=reason, notes=getattr(exc, "__notes__", []))
        snapshot("end")
        stages = [e["stage"] for e in events if e["event"] == "stage"]
        choice = next((e["branch"] for e in events if e["event"] == "choice"), None)
        donor = checks.get("donor")
        offset = None if not donor else (np.array(donor["center_mm"]) - 1000 * MEET).tolist()
        row = dict(**case, world=digest.hexdigest(), result=status, reason=reason,
                   branch=choice, last_stage=stages[-1] if stages else None,
                   shared="shared" in checks, release_command="air_release" in stages,
                   independent="clear" in checks, receiver_confirmed="receiver" in checks,
                   collision=any(e["event"] == "collision" for e in events),
                   donor_offset_mm=offset, sim_s=round(cell.data.time, 6), **checks["end"])
        save(path / "events.json", events)
        save(path / "checks.json", checks)
        save(path / "summary.json", row)
        return row


def freeze():
    entry = Path("scripts/validate_multi_arm_cell_v4.py")
    return {**sources(), entry.as_posix(): hashlib.sha256(entry.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=9601)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if min(args.repeats, args.workers) < 1 or args.start < 0:
        parser.error("invalid study parameters")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    frozen = freeze()
    plan = list(design(args.start, args.repeats))
    save(root / "plan.json", dict(cases=plan, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  max_error_mm=LIMIT_MM, max_angle_deg=LIMIT_DEG,
                                  injection="supply observations only, identical for three frames"))
    worlds, rows = {}, []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(run_one, [(root, case) for case in plan]):
            if worlds.setdefault(r["seed"], r["world"]) != r["world"]:
                raise RuntimeError("initial state mismatch")
            rows.append(r)
            print(key(r), r["result"], r["last_stage"], r["reason"], flush=True)
    if frozen != freeze():
        raise RuntimeError("source or asset drift")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})
