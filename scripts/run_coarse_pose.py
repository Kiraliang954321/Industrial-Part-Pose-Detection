"""Run the fixed-fixture coarse pose development batch offline."""

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path

import cv2
import mujoco
import numpy as np

from yolo_conveyor.coarse_pose.control import Settings, run_loop, signed_delta_deg
from yolo_conveyor.coarse_pose.station import SETTLE_STEPS, Station
from yolo_conveyor.coarse_pose.vision import StationVision


@dataclass(frozen=True)
class Case:
    name: str
    kind: str
    initial_deg: float | None
    target_deg: float
    occluded: bool = False
    max_steps: int = 4


def cases(target: float) -> list[Case]:
    return [
        Case(name, "screw", target + offset, target)
        for name, offset in (
            ("aligned", 0), ("near_aligned", 8), ("inside_positive", 14),
            ("inside_negative", -14), ("on_boundary", 15),
            ("outside_positive", 16), ("outside_negative", -16),
            ("partial_turn", 65), ("large_turn", -100), ("reverse", 180),
        )
    ] + [
        Case("wraparound", "screw", 350, 10),
        Case("alternate_target", "screw", target + 20, target + 90),
        Case("wrong_disk", "wrong_part", None, target),
        Case("empty", "empty", None, target),
        Case("occluded_shape", "screw", 0, target, occluded=True),
        Case("occluded_head_tip", "screw", 108, target, occluded=True),
        Case("limited_budget", "screw", target + 120, target, max_steps=1),
    ]


def run_case(station: Station, vision: StationVision, case: Case):
    settings = Settings(case.target_deg, max_steps=case.max_steps)
    station.reset(case.kind, case.initial_deg, occluded=case.occluded)
    frames = []

    def observe():
        frames.append(station.render())
        return vision.observe(frames[-1])

    result = run_loop(observe, station.move, settings)
    final_deg = station.joint_deg_for_scoring() if case.kind == "screw" else None
    error = None if final_deg is None else abs(signed_delta_deg(case.target_deg, final_deg))
    virtual_steps = round(float(station.data.time) / float(station.model.opt.timestep))
    if virtual_steps != len(result.commands_deg) * SETTLE_STEPS:
        raise RuntimeError("simulation step count does not match completed adjustments")
    return {
        **asdict(case),
        **asdict(result),
        "initial_label_correct": result.observations[0].label == case.kind,
        "initial_direction_estimable": result.observations[0].angle_deg is not None,
        "final_gt_deg": final_deg,
        "final_gt_error_deg": error,
        "final_gt_within_tolerance": None if error is None else error <= settings.tolerance_deg,
        "virtual_adjustments": len(result.commands_deg),
        "mujoco_steps": virtual_steps,
        "rgb_frames": len(frames),
        "gt_replay_adjustments": 0,
    }, (frames[0], frames[-1])


def summarize(rows: list[dict], target: float) -> dict:
    screws = [row for row in rows if row["kind"] == "screw"]
    visible = [row for row in screws if not row["occluded"]]
    adjusted = [row for row in screws if row["virtual_adjustments"]]
    accepted = [row for row in rows if row["status"] == "PASS"]
    errors = [row["final_gt_error_deg"] for row in accepted if row["final_gt_error_deg"] is not None]
    return {
        "evidence": "deterministic development examples; not a held-out or physical evaluation",
        "settings": asdict(Settings(target)),
        "versions": {"mujoco": mujoco.__version__, "opencv": cv2.__version__, "numpy": np.__version__},
        "cases": len(rows),
        "screw_cases": len(screws),
        "unoccluded_screw_cases": len(visible),
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "non_pass_reasons": dict(Counter(row["reason"] for row in rows if row["status"] != "PASS")),
        "initial_correct_label_all": [sum(row["initial_label_correct"] for row in rows), len(rows)],
        "initial_correct_label_screws": [sum(row["initial_label_correct"] for row in screws), len(screws)],
        "initial_directed_angle_screws": [sum(row["initial_direction_estimable"] for row in screws), len(screws)],
        "initial_directed_angle_unoccluded_screws": [
            sum(row["initial_direction_estimable"] for row in visible), len(visible)
        ],
        "visual_pass_all": [len(accepted), len(rows)],
        "final_gt_within_tolerance_all_screws": [
            sum(row["final_gt_within_tolerance"] for row in screws), len(screws)
        ],
        "visual_pass_and_gt_within_tolerance_all_screws": [
            sum(row["final_gt_within_tolerance"] is True for row in accepted), len(screws)
        ],
        "gt_within_tolerance_among_visual_passes": [
            sum(row["final_gt_within_tolerance"] is True for row in accepted), len(accepted)
        ],
        "zero_adjustment_visual_pass_all": [sum(not row["virtual_adjustments"] for row in accepted), len(rows)],
        "adjusted_visual_pass_screws": [sum(row["status"] == "PASS" for row in adjusted), len(adjusted)],
        "visual_pass_gt_error_min_max_deg": [min(errors), max(errors)] if errors else None,
        "virtual_adjustments": sum(row["virtual_adjustments"] for row in rows),
        "mujoco_steps": sum(row["mujoco_steps"] for row in rows),
        "rgb_case_frames": sum(row["rgb_frames"] for row in rows),
        "rgb_empty_reference_frames": 1,
        "gt_replay_adjustments": sum(row["gt_replay_adjustments"] for row in rows),
        "real_motion_gate": "CLOSED",
    }


def write_rgb(path: Path, rgb: np.ndarray) -> None:
    ok, encoded = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError(f"cannot encode {path.name}")
    path.write_bytes(encoded.tobytes())


def write_json(path: Path, value) -> None:
    path.write_bytes((json.dumps(value, indent=2, allow_nan=False) + "\n").encode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-deg", type=float, default=0.0, help="default recipe angle in degrees")
    parser.add_argument("--out", type=Path, required=True, help="new output directory (never overwritten)")
    args = parser.parse_args()
    try:
        target = Settings(args.target_deg).target_deg % 360
    except ValueError as error:
        parser.error(str(error))
    if args.out.exists():
        parser.error("--out already exists; choose a new output directory")
    station = Station()
    rows = []
    examples = {}
    try:
        station.reset("empty", None)
        vision = StationVision(station.render())
        for case in cases(target):
            row, before_after = run_case(station, vision, case)
            rows.append(row)
            if case.name in ("reverse", "alternate_target", "occluded_head_tip"):
                examples[case.name] = before_after
    finally:
        station.close()
    summary = summarize(rows, target)
    args.out.mkdir(parents=True, exist_ok=False)
    for name, (before, after) in examples.items():
        write_rgb(args.out / f"{name}_before.png", before)
        write_rgb(args.out / f"{name}_after.png", after)
    write_json(args.out / "cases.json", rows)
    write_json(args.out / "summary.json", summary)
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
