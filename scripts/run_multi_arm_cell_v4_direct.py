"""Freeze paired nominal R2 installations and two signed pin faults."""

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
from yolo_conveyor.multi_arm_cell.v4.direct import Direct, PinCell, score_pin, SITE
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate, photograph, save, sources


def design(start, count):
    for i in range(count * 2):
        for policy, mm in (("A", 0), ("B", 0), ("C", 0), ("C", -7), ("C", 7)):
            yield dict(seed=start + i, face="back" if i % 2 else "front", policy=policy, mm=mm)


def simulate(job):
    root, case, image = job
    path = root / f"{case['seed']}-{case['policy']}{case['mm']:+d}"
    path.mkdir()
    events, checks = [], {}
    with PinCell(ASSETS, [Spec("bearing", case["face"])], case["seed"],
                 shaft_offset=case["mm"] / 1000) as cell:
        initial = hashlib.sha256()
        for arr in (cell.data.qpos, cell.data.qvel, cell.data.ctrl):
            initial.update(arr.tobytes())

        def record(event, **fields):
            events.append(dict(s=round(cell.data.time, 6), event=event, **fields))
            if image and event == "stage" and fields["stage"] in ("B_insert", "B_release"):
                photograph(cell, path / (fields["stage"] + ".png"), [*SITE.xy, SITE.z + .010])

        def snapshot(label):
            checks[label] = score_pin(cell) if label in ("parked", "seated") else evaluate(cell)

        trial = Direct(cell, record, snapshot)
        reason = None
        try:
            outcome = trial.assemble(case["policy"])
        except (Uncertain, MotionFault) as exc:
            outcome = "REJECT" if isinstance(exc, Uncertain) else "STOP"
            reason = str(exc)
            record(outcome, reason=reason, notes=getattr(exc, "__notes__", []))
        score = score_pin(cell)
        if image and cell.renderer is not None:
            photograph(cell, path / "end.png", [*SITE.xy, SITE.z + .010])
            if not cv2.imwrite(str(path / "top.png"), cell.capture("B")):
                raise OSError(path)
        prepare = "finish" in checks and accepted(checks["finish"])
        release = any(e.get("stage") == "B_release" for e in events)
        installed = (outcome == "SEATED" and prepare and release and
                     all(checks[k]["assembled"] for k in ("parked", "seated")))
        retreated = (outcome == "BLOCKED" and not release and score["retained"] and
                     score["depth_mm"] < 0 and any(e.get("stage") == "B_retreat_held" for e in events))
        row = dict(**case, initial=initial.hexdigest(), xml=hashlib.sha256(cell.xml.encode()).hexdigest(),
                   outcome=outcome, reason=reason, sim_s=round(cell.data.time, 6),
                   branch=next((e["branch"] for e in events if e["event"] == "choice"), None),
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
    parser.add_argument("--start", type=int, default=9701)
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
                                  displaced="held retreat without release and negative insertion depth"))
    jobs = [(root, c, c["seed"] == args.start + 1 and c["policy"] == "C") for c in cases]
    rows, initial, xml = [], {}, {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for r in pool.map(simulate, jobs):
            if (initial.setdefault(r["seed"], r["initial"]) != r["initial"]
                    or xml.setdefault((r["seed"], r["mm"]), r["xml"]) != r["xml"]):
                raise RuntimeError("unpaired state")
            rows.append(r)
            print(r["seed"], r["policy"], r["mm"], r["outcome"], r["reason"], flush=True)
    if fingerprint() != frozen:
        raise RuntimeError("source or asset drift")
    save(root / "results.json", rows)
    save(root / "manifest.json", {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(root.rglob("*")) if p.is_file()})


if __name__ == "__main__":
    main()
