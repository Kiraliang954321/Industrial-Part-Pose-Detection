"""Read-only project inference for stills, videos and source-stamped replay archives."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from yolo_conveyor.arm_station.motion import Model
from yolo_conveyor.arm_station.vision import (
    BearingVision,
    PartInspector,
    Plane,
    archive_frames,
    local_frames,
)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("path", type=Path)
    p.add_argument(
        "--archive-case", help="path is an existing bearing_replay fixtures.json"
    )
    p.add_argument("--segment", type=int, choices=(0, 1), default=0)
    p.add_argument("--limit", type=int, default=24)
    p.add_argument(
        "--reader",
        choices=("bearing", "a1_cpu", "a1_rknn", "screw_cv"),
        default="bearing",
    )
    args = p.parse_args()
    reader = (
        BearingVision(Plane(Model().config["camera"]))
        if args.reader == "bearing"
        else PartInspector(args.reader, ROOT / "runs/arm-station/models/a1.rknn")
    )
    packets = (
        archive_frames(args.path, args.archive_case, args.segment)
        if args.archive_case
        else local_frames(args.path, limit=args.limit)
    )
    try:
        for packet in packets:
            print(
                json.dumps(
                    {
                        "source": asdict(packet.stamp),
                        "index": packet.decoded_frame_index,
                        "reading": reader.observe([packet.bgr])[0],
                        "physical_gate": "CLOSED",
                    }
                )
            )
    finally:
        reader.close()


if __name__ == "__main__":
    main()
