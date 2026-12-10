"""A1 RK3566 FP16 detector. Only detection candidates, never motion permits."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import time

import cv2
import numpy as np

LABELS = ("bearing_front", "bearing_back", "bearing_tilted",
          "gear_front", "gear_back", "gear_tilted")
INPUT_SIZE = 640
CONF = 0.2
IOU = 0.7
MODEL_SHA256 = "4b85a432b0c347d53cd084096876f4ede8d65c863c4adc16ef07ac3b8216e1c3"


@dataclass(frozen=True)
class ImageTransform:
    width: int
    height: int
    scale_x: float
    scale_y: float
    left: int
    top: int

    def restore(self, xyxy):
        x1, y1, x2, y2 = map(float, xyxy)
        return [
            float(np.clip((x1 - self.left) / self.scale_x, 0, self.width)),
            float(np.clip((y1 - self.top) / self.scale_y, 0, self.height)),
            float(np.clip((x2 - self.left) / self.scale_x, 0, self.width)),
            float(np.clip((y2 - self.top) / self.scale_y, 0, self.height)),
        ]


def prepare(frame):
    """Letterbox BGR into contiguous RGB uint8 NHWC; RKNN performs /255."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        raise ValueError("Expected a uint8 BGR image")
    h, w = frame.shape[:2]
    if not h or not w:
        raise ValueError("Empty image")
    scale = min(INPUT_SIZE / w, INPUT_SIZE / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    left, top = (INPUT_SIZE - nw) // 2, (INPUT_SIZE - nh) // 2
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR) if (nw, nh) != (w, h) else frame
    canvas = np.full((INPUT_SIZE, INPUT_SIZE, 3), 114, np.uint8)
    canvas[top:top + nh, left:left + nw] = resized
    rgb = np.ascontiguousarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)[None])
    return rgb, ImageTransform(w, h, nw / w, nh / h, left, top)


def decode(output, transform):
    """Decode the verified six-class YOLO26 export, with classwise NMS."""
    arr = np.asarray(output)
    if arr.shape == (1, 10, 8400):
        pred = arr[0].T.astype(np.float32)
    elif arr.shape == (1, 8400, 10):
        pred = arr[0].astype(np.float32)
    else:
        raise ValueError(f"Unexpected A1 output shape: {arr.shape}")
    if not np.isfinite(pred).all():
        raise ValueError("Non-finite model output")
    cls = pred[:, 4:].argmax(1)
    score = pred[np.arange(len(pred)), 4 + cls]
    mask = (score >= CONF) & (pred[:, 2] > 0) & (pred[:, 3] > 0)
    xywh, score, cls = pred[mask, :4].copy(), score[mask], cls[mask]
    xywh[:, :2] -= xywh[:, 2:] / 2
    results = []
    for label in np.unique(cls):
        idx = np.flatnonzero(cls == label)
        keep = cv2.dnn.NMSBoxes(xywh[idx].tolist(), score[idx].tolist(), CONF, IOU)
        for j in np.asarray(keep).reshape(-1):
            k = idx[int(j)]
            x, y, w, h = xywh[k]
            box = transform.restore((x, y, x + w, y + h))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            results.append({"class_id": int(label), "label": LABELS[int(label)],
                            "confidence": float(score[k]), "xyxy": box})
    return sorted(results, key=lambda r: r["confidence"], reverse=True)


class A1Detector:
    def __init__(self, model):
        self.model = Path(model)
        self.model_sha256 = hashlib.sha256(self.model.read_bytes()).hexdigest()
        if self.model_sha256 != MODEL_SHA256:
            raise ValueError("Model hash is not the verified A1 FP16 artifact")
        from rknnlite.api import RKNNLite
        self.runtime = RKNNLite(verbose=False)
        try:
            if self.runtime.load_rknn(str(self.model)) != 0:
                raise RuntimeError("RKNN model load failed")
            if self.runtime.init_runtime() != 0:
                raise RuntimeError("RKNN runtime initialization failed")
        except BaseException:
            self.runtime.release()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.runtime.release()

    def predict(self, frame):
        start = time.monotonic()
        tensor, transform = prepare(frame)
        prepared = time.monotonic()
        output = self.runtime.inference(inputs=[tensor], data_format=["nhwc"])
        inferred = time.monotonic()
        if output is None or len(output) != 1:
            raise RuntimeError("RKNN inference failed or unexpected output count")
        detections = decode(output[0], transform)
        done = time.monotonic()
        return detections, {
            "preprocess_ms": (prepared - start) * 1000,
            "inference_ms": (inferred - prepared) * 1000,
            "postprocess_ms": (done - inferred) * 1000,
            "processing_ms": (done - start) * 1000,
        }


def annotate(frame, detections):
    out = frame.copy()
    for d in detections:
        x1, y1, x2, y2 = map(int, d["xyxy"])
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 255, 0), 2)
        cv2.putText(out, f'{d["label"]} {d["confidence"]:.3f}',
                    (x1, max(20, y1 - 7)), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 0), 2)
    cv2.putText(out, "DEVELOPMENT ONLY | PHYSICAL GATE CLOSED", (12, 28),
                cv2.FONT_HERSHEY_SIMPLEX, .65, (0, 0, 255), 2)
    return out
