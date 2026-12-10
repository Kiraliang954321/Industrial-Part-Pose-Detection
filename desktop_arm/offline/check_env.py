"""Offline environment, artifact identity and optional A1 archive staging."""

import argparse
import hashlib
import importlib.util
import json
import platform
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from yolo_conveyor.arm_station.motion import Model
from yolo_conveyor.arm_station.portable import MODELS, PortableGallery
from yolo_conveyor.arm_station.sdk import Controller
from yolo_conveyor.arm_station.vision import Plane
from yolo_conveyor.bearing_replay.render import draw_bearing
from yolo_conveyor.bearing_replay.vision import ROOT_WEIGHT, WEIGHT_SHA256
from yolo_conveyor.edge_runtime.a1 import MODEL_SHA256

A1_ONNX = "2a58c9d4f3adf5df7f9966706e227c63ca1e6c128995d3b7468d863394258219"


def identity(path, expected):
    if not path.is_file():
        return "MISSING"
    return (
        "MATCH"
        if hashlib.sha256(path.read_bytes()).hexdigest() == expected
        else "MISMATCH"
    )


def stage(directory):
    MODELS.mkdir(parents=True, exist_ok=True)
    for name, target, expected in (
        ("a1.onnx", "a1.onnx", A1_ONNX),
        ("a1-rk3566-fp16.rknn", "a1.rknn", MODEL_SHA256),
    ):
        src, dst = directory / name, MODELS / target
        if identity(src, expected) != "MATCH":
            raise ValueError(f"wrong archive input: {name}")
        if not dst.exists():
            with src.open("rb") as inp, dst.open("xb") as out:
                shutil.copyfileobj(inp, out)
        if identity(dst, expected) != "MATCH":
            raise ValueError(f"wrong staged artifact: {dst}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stage-a1", type=Path)
    p.add_argument(
        "--portable",
        action="store_true",
        help="require and run CPU ONNX instead of torch",
    )
    p.add_argument("--inventory", action="store_true")
    args = p.parse_args()
    if args.stage_a1:
        stage(args.stage_a1)
    report = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "compiler": shutil.which("g++") or shutil.which("clang++"),
        "physical_gate": "CLOSED",
        "portable": args.portable,
        "packages": {
            k: importlib.util.find_spec(k) is not None
            for k in (
                "cv2",
                "numpy",
                "PIL",
                "torch",
                "ultralytics",
                "onnxruntime",
                "serial",
                "rknn",
                "rknnlite",
            )
        },
        "gallery_pt": identity(ROOT_WEIGHT, WEIGHT_SHA256),
        "a1_onnx": identity(MODELS / "a1.onnx", A1_ONNX),
        "a1_rknn": identity(MODELS / "a1.rknn", MODEL_SHA256),
    }
    if args.inventory:
        records = json.loads(
            (ROOT / "docs/handoff/runtime-environment.json").read_text("utf-8")
        )
        report["historical_models"] = {
            m["path"]: identity(ROOT / m["path"], m["sha256"])
            for m in records["models"]
        }
        report["archive_directories_present"] = {
            name: (ROOT / folder / name).is_dir()
            for folder, name in (
                ("runs", "annular"),
                ("runs", "pose-cell"),
                ("runs", "active-pose"),
                ("runs", "screw-orientation"),
                ("data", "annular"),
                ("data", "robot-assets"),
            )
        }
    profile = Model()
    Plane(profile.config["camera"])
    with Controller() as arm:
        s = arm.status()
        report["simulator"] = {
            "mask": s.mask,
            "cap": s.cap,
            "firmware": "NANO_ARM_CONTROL V3",
        }
    if args.portable:
        row = PortableGallery().observe([draw_bearing("front", 0, 19011)])[0]
        report["portable_probe"] = row
        good = row["reason"] == "ok" and row["face"] == "front"
    else:
        good = report["gallery_pt"] == "MATCH" and all(
            report["packages"][k] for k in ("torch", "ultralytics")
        )
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if good and report["simulator"]["mask"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
