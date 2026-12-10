"""Pixel-only inference, fixed-plane calibration and read-only media adapters."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import deque
from pathlib import Path

import cv2
import numpy as np

from ..bearing_replay.contracts import FramePacket, SourceStamp
from ..bearing_replay.vision import FrozenBearingReader
from .motion import numbers
from .transport import ROOT


class Plane:
    def __init__(self, c):
        if c["domain"] != "SIMULATION_ONLY" or c["image_size"] != [256, 256]:
            raise ValueError("wrong calibration domain or image size")
        self.h = np.array([numbers(row, 3) for row in c["pixel_to_plane"]], dtype=float)
        if (
            self.h.shape != (3, 3)
            or not np.isfinite(np.linalg.cond(self.h))
            or np.linalg.cond(self.h) > 1e8
        ):
            raise ValueError("singular or ill-conditioned homography")
        (self.z,) = numbers([c["plane_z_mm"]], 1)
        self.roi = numbers(c["roi_px"], 4)
        x1, y1, x2, y2 = self.roi
        if not (0 <= x1 < x2 < 256 and 0 <= y1 < y2 < 256 and 0 <= self.z <= 1000):
            raise ValueError("invalid plane or ROI")

    def transform(self, pixel):
        x, y = numbers(pixel, 2)
        left, top, right, bottom = self.roi
        if not left <= x <= right or not top <= y <= bottom:
            raise ValueError("outside_calibrated_roi")
        a, b, w = self.h @ [x, y, 1.0]
        if abs(w) < 1e-8 or not np.isfinite([a / w, b / w]).all():
            raise ValueError("invalid_projection")
        return [float(a / w), float(b / w), self.z]


class BearingVision:
    """Implements AppearanceReader and preserves the original three-frame vote."""

    def __init__(self, plane, reader=None):
        self.plane = plane
        self.reader = (
            reader if reader is not None else FrozenBearingReader(device="cpu")
        )

    def observe(self, images):
        results = []
        for r in self.reader.observe(images):
            row = dict(
                r,
                part=None,
                decision="HOLD",
                observable=None,
                candidate_mm=None,
                correction=None,
                confidence=r.get("similarity"),
                score_kind="cosine_similarity",
                angle_about_axis_deg=None,
            )
            if r["reason"] == "ok":
                try:
                    xyz = self.plane.transform(r["center_px"])
                except ValueError as exc:
                    row["reason"] = str(exc)
                else:
                    row.update(
                        part="bearing",
                        decision="CANDIDATE",
                        observable=r["face"],
                        candidate_mm=xyz,
                        correction="flip_to_front" if r["face"] == "back" else "keep",
                    )
            results.append(row)
        return results

    def close(self):
        if hasattr(self.reader, "close"):
            self.reader.close()


class PartInspector:
    """Optional project A1 RGB detector and fixed-station screw direction baseline."""

    def __init__(self, kind, rknn=None):
        self.kind = kind
        if kind == "a1_rknn":
            from ..edge_runtime.a1 import A1Detector

            self.engine = A1Detector(rknn)
        elif kind == "a1_cpu":
            from ultralytics import YOLO

            path = ROOT / "runs/annular/20261031-train-v1/fit/weights/best.pt"
            if (
                hashlib.sha256(path.read_bytes()).hexdigest()
                != "c281106e782be9b86378d7337ab5663c17f296d845741f9647f45a992040e518"
            ):
                raise ValueError("A1 identity mismatch")
            self.engine = YOLO(str(path))
        elif kind == "screw_cv":
            from ..coarse_pose.vision import StationVision

            self.engine = StationVision(np.full((320, 320, 3), 224, dtype=np.uint8))
        else:
            raise ValueError("unknown vision profile")

    def observe(self, images):
        rows = []
        for frame in images:
            row = {
                "part": None,
                "confidence": None,
                "observable": None,
                "candidate_mm": None,
                "correction": None,
                "decision": "HOLD",
                "reason": "diagnostic_only",
                "center_px": None,
            }
            if self.kind == "screw_cv":
                if frame.shape != (320, 320, 3):
                    row["reason"] = "image_format"
                else:
                    obs = self.engine.observe(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    row.update(
                        part=obs.label,
                        observable=obs.angle_deg,
                        reason=obs.reason or "diagnostic_only",
                    )
            else:
                if self.kind == "a1_cpu":
                    pred = self.engine.predict(
                        frame, imgsz=640, conf=0.2, device="cpu", verbose=False
                    )[0]
                    items = [
                        {
                            "label": pred.names[int(box.cls.item())],
                            "confidence": float(box.conf.item()),
                            "xyxy": box.xyxy[0].tolist(),
                        }
                        for box in pred.boxes
                    ]
                else:
                    items, _ = self.engine.predict(frame)
                row["detections"] = items
                if len(items) == 1:
                    item = items[0]
                    part, face = item["label"].split("_", 1)
                    x1, y1, x2, y2 = item["xyxy"]
                    row.update(
                        part=part,
                        observable=face,
                        confidence=item["confidence"],
                        center_px=[(x1 + x2) / 2, (y1 + y2) / 2],
                    )
            rows.append(row)
        return rows

    def close(self):
        if self.kind == "a1_rknn":
            self.engine.runtime.release()


def local_frames(path, *, limit=120):
    """Source-stamped still/video iterator. An uploaded clip is inspection-only."""
    from PIL import Image

    path = Path(path)
    if (
        not path.is_file()
        or path.stat().st_size > 64 * 1024 * 1024
        or not 1 <= limit <= 120
    ):
        raise ValueError("invalid local media or sample limit")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    source_id = "media-" + digest[:20]

    def packet(i, t, frame):
        return FramePacket(SourceStamp(source_id, i, t), frame, path.name, digest, i, t)

    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"BM")):
        with Image.open(path) as image:
            if image.width * image.height > 8192 * 4096:
                raise ValueError("image exceeds pixel budget")
            frame = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)
        yield packet(0, 0.0, frame)
        return
    if not (data[4:8] == b"ftyp" or (data[:4] == b"RIFF" and data[8:12] == b"AVI ")):
        raise ValueError("use PNG, JPEG, BMP, AVI or MP4")
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if (
            not capture.isOpened()
            or not 0 < fps <= 1000
            or capture.get(cv2.CAP_PROP_FRAME_WIDTH)
            * capture.get(cv2.CAP_PROP_FRAME_HEIGHT)
            > 8192 * 4096
        ):
            raise ValueError("invalid video stream")
        for i in range(limit):
            ok, frame = capture.read()
            if not ok:
                if i == 0:
                    raise ValueError("empty video")
                break
            yield packet(i, i / fps, frame)
    finally:
        capture.release()


def archive_frames(manifest, case, segment):
    """Recover the original FFV1 experiment's source stamps, including injected stale stamps."""
    from ..bearing_replay.fixtures import Clip, decode_clip

    path = Path(manifest).resolve()
    if path.stat().st_size > 8 * 1024 * 1024 or segment not in (0, 1):
        raise ValueError("invalid replay manifest or segment")
    entries = json.loads(path.read_text("utf-8"))["fixtures"]
    matches = [entry for entry in entries if entry["case"] == case]
    if len(matches) != 1:
        raise ValueError("expected one matching archive case")
    row = matches[0]["segments"][segment]
    clip_path = (path.parent / row["file"]).resolve()
    if (
        not clip_path.is_relative_to(path.parent)
        or clip_path.stat().st_size > 64 * 1024 * 1024
    ):
        raise ValueError("invalid replay clip path or size")
    stamps = tuple(SourceStamp(**v) for v in row["reported_packet_stamps"])
    if len(stamps) != 3:
        raise ValueError("expected three source stamps")
    clip = Clip(
        clip_path,
        row["file"],
        row["sha256"],
        (),
        stamps,
        tuple(row["rendered_pixel_sha256"]),
    )
    packets = decode_clip(clip)
    if [hashlib.sha256(p.bgr.tobytes()).hexdigest() for p in packets] != list(
        clip.pixel_hashes
    ):
        raise ValueError("decoded archive pixels differ from manifest")
    return packets


class CameraInput:
    """Bounded three-frame mailbox for an acquisition callback. Never assigns new capture times."""

    def __init__(self):
        self.frames = deque(maxlen=3)
        self.changed = threading.Condition()

    def publish(self, stamp, bgr):
        if (
            not isinstance(stamp, SourceStamp)
            or not isinstance(bgr, np.ndarray)
            or bgr.dtype != np.uint8
            or bgr.ndim != 3
            or bgr.shape[2] != 3
        ):
            raise ValueError("provide the original source identity and uint8 BGR frame")
        frame = FramePacket(
            stamp, bgr.copy(), "camera", "", stamp.frame_number, stamp.captured_at_s
        )
        with self.changed:
            self.frames.append(frame)
            self.changed.notify_all()

    def acquire(self, count, *, timeout_s):
        from .transport import deadline

        if type(count) is not int or not 1 <= count <= 3:
            raise ValueError("capture window must contain 1..3 frames")
        with self.changed:
            if not self.changed.wait_for(
                lambda: len(self.frames) >= count, deadline(timeout_s)
            ):
                raise TimeoutError("camera acquisition deadline")
            return tuple(self.frames.popleft() for _ in range(count))
