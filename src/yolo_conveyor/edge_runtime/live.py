"""Bounded camera-to-RKNN development demo; no control or automatic image retention."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

import cv2
import numpy as np

from .a1 import A1Detector, CONF, IOU, LABELS, annotate
from .camera import Camera, Frame

DEFAULT_MODEL = "/userdata/industrial/models/a1-edge-20261202/a1-rk3566-fp16.rknn"
DEFAULT_CAMERA = "/dev/v4l/by-id/usb-Generic_Web_Camera_20250708V1.000-video-index0"


def summarize(rows, elapsed):
    keys = ("wait_ms", "preprocess_ms", "inference_ms", "postprocess_ms",
            "processing_ms", "software_frame_age_ms")
    stats = {}
    for k in keys:
        values = [r[k] for r in rows]
        stats[k] = {"median": round(float(np.median(values)), 3),
                    "p95": round(float(np.percentile(values, 95)), 3),
                    "mean": round(float(np.mean(values)), 3)}
    return {"processed_frames": len(rows), "elapsed_s": round(elapsed, 3),
            "processing_fps": round(len(rows) / elapsed, 3), "timings": stats,
            "frames_with_candidates": sum(bool(r["detections"]) for r in rows),
            "candidate_counts": dict(Counter(d["label"] for r in rows for d in r["detections"]))}


def process(detector, item, wait_ms):
    detections, timings = detector.predict(item.image)
    age = (time.monotonic() - item.delivered_at) * 1000
    return {"frame_seq": item.seq, "wait_ms": wait_ms, **timings,
            "software_frame_age_ms": age, "detections": detections}


def run_camera(args, detector):
    rows = []
    seq = 0
    with Camera(args.camera, args.width, args.height, args.fps) as cam:
        for _ in range(args.warmup):
            item = cam.latest.wait_after(seq, args.frame_timeout)
            seq = item.seq
            detector.predict(item.image)
        start = time.monotonic()
        captured_before = cam.latest.count
        for _ in range(args.frames):
            waiting = time.monotonic()
            item = cam.latest.wait_after(seq, args.frame_timeout)
            seq = item.seq
            row = process(detector, item, (time.monotonic() - waiting) * 1000)
            rows.append(row)
            if args.print_frames:
                print(json.dumps(row, ensure_ascii=False), flush=True)
        elapsed = time.monotonic() - start
        captured = cam.latest.count - captured_before
        report = summarize(rows, elapsed)
        report.update({"mode": "camera", "camera_device": args.camera,
                       "camera_mode": cam.mode, "camera_deliveries_during_window": captured,
                       "camera_delivery_fps_approx": round(captured / elapsed, 3),
                       "skipped_between_processed": rows[-1]["frame_seq"] - rows[0]["frame_seq"] + 1 - len(rows)})
    return report, rows, item.image


def run_image(args, detector):
    image = cv2.imread(str(args.image))
    if image is None:
        raise ValueError(f"Cannot read image: {args.image}")
    for _ in range(args.warmup):
        detector.predict(image)
    rows = []
    start = time.monotonic()
    for i in range(args.frames):
        rows.append(process(detector, Frame(i + 1, time.monotonic(), image), 0))
    report = summarize(rows, time.monotonic() - start)
    report.update({"mode": "image", "image": str(args.image)})
    return report, rows, image


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--camera", default=DEFAULT_CAMERA)
    p.add_argument("--image", type=Path, help="Use one supplied still image instead of opening a camera")
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--frames", type=int, default=40)
    p.add_argument("--warmup", type=int, default=5)
    p.add_argument("--frame-timeout", type=float, default=5)
    p.add_argument("--report", type=Path, help="New JSON report path; never overwrites an existing file")
    p.add_argument("--snapshot", type=Path, help="Optional one final annotated PNG/JPEG, saved locally on the device")
    p.add_argument("--print-frames", action="store_true", help="Print frame records in addition to summary")
    args = p.parse_args(argv)
    if args.frames < 1 or args.warmup < 0 or min(args.width, args.height, args.fps, args.frame_timeout) <= 0:
        p.error("Invalid frame count, warmup, camera mode or timeout")
    for path in (args.report, args.snapshot):
        if path is not None and path.exists():
            p.error(f"Output already exists: {path}")
    if args.snapshot is not None and args.snapshot.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        p.error("Snapshot must be PNG or JPEG")
    if args.report is not None and args.report == args.snapshot:
        p.error("Report and snapshot must use different paths")
    cv2.setNumThreads(2)
    with A1Detector(args.model) as detector:
        report, rows, image = run_image(args, detector) if args.image else run_camera(args, detector)
        report.update({"model_sha256": detector.model_sha256, "labels": list(LABELS),
                       "confidence_threshold": CONF, "nms_iou_threshold": IOU,
                       "warmup": args.warmup, "scope": "development smoke test only",
                       "physical_gate": "CLOSED", "actuator_commands": 0,
                       "frame_age_scope": "software read-return to result; not sensor exposure-to-result",
                       "image_retained": args.snapshot is not None})
    if args.snapshot is not None:
        ok, encoded = cv2.imencode(args.snapshot.suffix, annotate(image, rows[-1]["detections"]))
        if not ok:
            raise RuntimeError("Snapshot encoding failed")
        with args.snapshot.open("xb") as f:
            f.write(encoded.tobytes())
    if args.report is not None:
        with args.report.open("x", encoding="utf-8") as f:
            json.dump({**report, "frames": rows}, f, ensure_ascii=False, indent=2)
            f.write("\n")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
