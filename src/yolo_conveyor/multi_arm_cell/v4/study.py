"""Freeze first, then compare A/B/C on identical simulated single-part worlds."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import platform

import cv2
import mujoco
import numpy as np

from ..motion import MotionFault
from ..observation import Uncertain
from ..v2.scene import Spec
from ..v3.scene import Cell
from .handover import DWELL, TARGET, Trial

ASSETS = Path("data/robot-assets/panda-a662de6")
LIMIT_MM = 2.
LIMIT_DEG = 4.


def save(path, content):
    with path.open("x", encoding="utf-8") as f:
        json.dump(content, f, indent=2, allow_nan=False, ensure_ascii=False)


def sources():
    files = [*Path("src/yolo_conveyor").rglob("*.py"), Path("scripts/run_multi_arm_cell_v4.py"),
             *[p for p in ASSETS.rglob("*") if p.is_file()]]
    return {p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}


def cases(start, repeats):
    return [dict(seed=start + i * 6 + j * 2 + k, recipe=recipe, face=face, policy=policy)
            for i in range(repeats) for j, recipe in enumerate(("bearing", "gear", "gear_l"))
            for k, face in enumerate(("front", "back")) for policy in "ABC"]


def photograph(cell, path, target):
    camera = mujoco.MjvCamera()
    camera.lookat[:] = target
    camera.azimuth, camera.elevation, camera.distance = 114, -18, .245
    options = mujoco.MjvOption()
    options.geomgroup[3] = 0
    cell.renderer.update_scene(cell.data, camera=camera, scene_option=options)
    if not cv2.imwrite(str(path), cv2.cvtColor(cell.renderer.render(), cv2.COLOR_RGB2BGR)):
        raise OSError(path)


def evaluate(cell):
    # Independent measurement only. No object transform reaches Trial.
    p = cell.data.xpos[cell.parts[0]]
    tilt = math.degrees(math.acos(np.clip(cell.data.xmat[cell.parts[0], 8], -1., 1.)))
    return dict(center_mm=(1000 * p).tolist(), error_mm=float(1000 * np.linalg.norm(p - TARGET)),
                angle_deg=tilt, donor=cell.arms["R1"].gripping(), receiver=cell.arms["R2"].gripping())


def accepted(score):
    return (score["receiver"] and not score["donor"]
            and score["error_mm"] <= LIMIT_MM and score["angle_deg"] <= LIMIT_DEG)


def simulate(job):
    root, case, pictures = job
    path = root / f"{case['seed']}-{case['policy']}"
    path.mkdir()
    events, checks = [], {}
    spec = Spec(case["recipe"], case["face"])
    with Cell(ASSETS, [spec], case["seed"]) as cell:
        digest = hashlib.sha256(cell.xml.encode())
        digest.update(cell.data.qpos.tobytes())
        digest.update(cell.data.qvel.tobytes())
        digest.update(cell.data.ctrl.tobytes())

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))

        def snapshot(label):
            checks[label] = evaluate(cell)
            if pictures:
                from .handover import MEET
                photograph(cell, path / f"{label}.png", TARGET if label == "finish" else MEET)

        trial = Trial(cell, record, snapshot)
        result, reason = "STOP", None
        try:
            trial.execute(case["policy"])
            result = "PASS" if accepted(checks["finish"]) else "OUT_OF_TOLERANCE"
        except (MotionFault, Uncertain) as exc:
            reason = str(exc)
            result = "REJECT" if isinstance(exc, Uncertain) else "STOP"
            record(result, reason=reason, notes=getattr(exc, "__notes__", []))
        score = evaluate(cell)
        record("end", outcome=result)
        save(path / "events.json", events)
        save(path / "checks.json", checks)
        row = dict(**case, world=digest.hexdigest(), result=result, reason=reason,
                   branch=next((e["branch"] for e in events if e["event"] == "choice"), None),
                   handoff_s=next((e["s"] for e in events if e.get("phase") == "clear"), None),
                   sim_s=events[-1]["s"], regrips=sum(e.get("stage") == "C_close" for e in events),
                   collision=any(e["event"] == "collision" for e in events), **score)
        save(path / "summary.json", row)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=9501)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if min(args.workers, args.repeats) < 1 or args.start < 0:
        parser.error("positive workers and repeats, nonnegative start required")
    root = args.output
    root.mkdir(parents=True, exist_ok=False)
    plan = cases(args.start, args.repeats)
    frozen = sources()
    save(root / "plan.json", dict(cases=plan, sha256=frozen, python=platform.python_version(),
                                  mujoco=mujoco.__version__, numpy=np.__version__, opencv=cv2.__version__,
                                  dwell_s=DWELL, max_error_mm=LIMIT_MM, max_angle_deg=LIMIT_DEG,
                                  selector={"front": "A", "back": "B"}))
    jobs = [(root, case, case["seed"] == args.start + 5 and case["policy"] == "B") for case in plan]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = []
        for row in pool.map(simulate, jobs):
            rows.append(row)
            print(row["seed"], row["policy"], row["result"], row["sim_s"], row["reason"], flush=True)
    if frozen != sources():
        raise RuntimeError("source or asset drift")
    for i in range(0, len(rows), 3):
        if len({r["world"] for r in rows[i:i + 3]}) != 1:
            raise RuntimeError("unpaired initial state")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})
