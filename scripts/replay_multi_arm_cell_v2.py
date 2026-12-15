"""Recompute optical detections from a run folder, without loading any world or evaluator."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.perception import Vision
from yolo_conveyor.multi_arm_cell.v2.recipes import RECIPES


def tcp_samples(path):
    """Use the archived TCP only, ignoring the scoring columns in the activity file."""
    samples = defaultdict(list)
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["arm"] == "R3":
                samples[row["job"]].append((float(row["sim_s"]), [float(row[f"tcp_{d}"]) for d in "xyz"]))
    return samples


def replay(directory):
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    camera = {name: {k: np.asarray(v) for k, v in data.items()} for name, data in config["cameras"].items()}
    samples = tcp_samples(directory / "activity.csv")
    images = {}

    def capture(name):
        image = cv2.imread(str(directory / images[name]))
        if image is None:
            raise OSError(f"missing image: {images[name]}")
        return image

    vision = Vision(capture, camera.__getitem__)
    checked = Counter()
    changed, offsets, ages = [], [], []
    recipes = {}
    with (directory / "events.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["event"] not in ("frame", "uncertain"):
                continue
            images = {Path(file).stem.split("-", 1)[1]: file for file in row["images"]}
            zone, job = row["zone"], row["job"]
            held = zone.endswith("_held")
            checked[zone] += 1
            try:
                if zone in ("A", "A_after"):
                    detected = vision.scan()
                elif held:
                    now = row["sim_s"]
                    arm = samples[job]
                    index = bisect_right(arm, now + 1e-8, key=lambda p: p[0]) - 1
                    if index < 0 or now - arm[index][0] > .02001 or job not in recipes:
                        raise ValueError(f"{job}: no fresh R3 sample or B observation")
                    ages.append(max(0., now - arm[index][0]) * 1000)
                    tcp = np.array(arm[index][1])
                    detected = [vision.held(zone.removesuffix("_held"), tcp, recipes[job])]
                else:
                    detected = [vision.inspect(zone, alternate=f"{zone}_alt" in images)]
                    if zone == "B":
                        recipes[job] = RECIPES[detected[0].recipe]
            except Uncertain as exc:
                if row["event"] != "uncertain" or (not held and str(exc) != row["reason"]):
                    changed.append({"frame": row["frame"], "zone": zone, "reason": str(exc)})
                continue
            # Consult the recorded detection only after recomputing from inputs.
            actual = json.loads(json.dumps([asdict(d) for d in detected]))
            reference = row.get("detections")
            if held and reference:
                offsets.append(float(1000 * np.linalg.norm(np.subtract(actual[0]["xyz"], reference[0]["xyz"]))))
                if all(reference[0][key] == actual[0][key] for key in ("recipe", "face")):
                    continue
            if actual != reference:
                changed.append({"frame": row["frame"], "zone": zone, "reason": "different detection"})
    return {"run": directory.name, "frames": dict(checked),
            "unheld_frames": sum(n for k, n in checked.items() if not k.endswith("_held")),
            "held_positions": len(offsets), "changed": changed,
            "held_tcp_age_max_ms": max(ages, default=None),
            "held_center_difference_p95_mm": float(np.percentile(offsets, 95)) if offsets else None,
            "held_center_difference_max_mm": max(offsets, default=None)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, help="new JSON file for replay discrepancies")
    args = parser.parse_args()
    rows = []
    for path in args.directories:
        result = replay(path)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        rows.append(result)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(rows, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
    return int(any(r["changed"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
