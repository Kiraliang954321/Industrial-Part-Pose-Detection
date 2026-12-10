"""One manually controlled camera/RKNN session shared by all Web clients."""
import threading
import time
from collections import deque
from contextlib import ExitStack
from pathlib import Path

import cv2

from .a1 import CONF, IOU, LABELS, MODEL_SHA256, A1Detector, annotate
from .camera import Camera
from .live import DEFAULT_CAMERA, DEFAULT_MODEL

PREVIEW_WIDTH = 800
PREVIEW_FPS = 2
JPEG_QUALITY = 70
FPS_WINDOW_S = 5.0
RESULT_STALE_S = 5.0
_LIVE_METRICS = ("detection_fps", "camera_fps", "preprocess_ms", "inference_ms",
                 "postprocess_ms", "processing_ms")
_STOP_MESSAGE = "Detection stopped by operator"


def encode_preview(image, detections):
    height, width = image.shape[:2]
    if width > PREVIEW_WIDTH:
        out_height = max(1, round(height * PREVIEW_WIDTH / width))
        image = cv2.resize(image, (PREVIEW_WIDTH, out_height))
        factors = (PREVIEW_WIDTH / width, out_height / height) * 2
        detections = [
            {**d, "xyxy": [v * k for v, k in zip(d["xyxy"], factors)]}
            for d in detections
        ]
    ok, jpeg = cv2.imencode(".jpg", annotate(image, detections),
                            [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise RuntimeError("Preview JPEG encoding failed")
    return jpeg.tobytes()


def _empty_metrics():
    return {
        "processed_frames": 0, "camera_frames": 0, "encoded_frames": 0,
        **dict.fromkeys(_LIVE_METRICS),
    }


class Monitor:
    def __init__(self, model=DEFAULT_MODEL, camera=DEFAULT_CAMERA):
        self._model = str(model)
        self._device = str(camera)
        self._cv = threading.Condition()
        self._worker = None
        self._stop = threading.Event()
        self._closed = False
        self._session = 0
        self._state = "idle"
        self._restartable = True
        self._error = None
        self._model_verified = False
        self._camera_state = "closed"
        self._mode = None
        self._active_slot = None
        self._metrics = _empty_metrics()
        self._result_at = None
        self._frame_seq = 0
        self._detections = []
        self._jpeg = None
        self._clients = set()
        self._next_token = 0

    def status(self):
        with self._cv:
            age = time.perf_counter() - self._result_at if self._state == "running" else None
            stale = age is not None and age > RESULT_STALE_S
            metrics = dict(self._metrics)
            if age is None or stale:
                metrics.update(dict.fromkeys(_LIVE_METRICS))
            return {
                "state": self._state, "session_id": self._session, "error": self._error,
                "restartable": self._restartable and not self._closed,
                "model": {
                    "name": "A1 YOLO26n FP16", "path": self._model,
                    "sha256": MODEL_SHA256, "verified": self._model_verified,
                    "confidence_threshold": CONF, "nms_iou_threshold": IOU, "labels": list(LABELS),
                },
                "camera": {"device": self._device, "state": self._camera_state,
                           "mode": dict(self._mode) if self._mode else None},
                "frame_seq": self._frame_seq, "metrics": metrics,
                "result_age_s": age, "result_stale": stale,
                "detections": [] if stale else list(self._detections),
                "stream_clients": len(self._clients),
                "physical_gate": "CLOSED",
            }

    def start(self):
        with self._cv:
            if self._worker is None and self._restartable and not self._closed:
                self._session += 1
                self._stop.clear()
                self._error = None
                self._model_verified = False
                self._mode = None
                self._metrics = _empty_metrics()
                self._result_at = None
                self._frame_seq = 0
                self._state = "starting"
                self._worker = threading.Thread(target=self._run, name="edge-detection", daemon=True)
                try:
                    self._worker.start()
                except RuntimeError as exc:
                    self._error = str(exc)
                    self._state = "error"
                    self._worker = None
            return self.status()

    def _end_streams(self):
        # Called with the condition held. Old readers must never join the next run.
        self._clients.clear()
        self._jpeg = None
        self._detections = []
        self._cv.notify_all()

    def stop(self):
        with self._cv:
            if self._worker is not None:
                self._state = "stopping"
                self._stop.set()
                if self._active_slot is not None:
                    self._active_slot.fail(_STOP_MESSAGE)
                self._end_streams()
            return self.status()

    def close(self, timeout=8.0):
        with self._cv:
            self._closed = True
            self.stop()
            worker = self._worker
        if worker is not None:
            worker.join(timeout)
            if worker.is_alive():
                raise RuntimeError("Detection worker has not released its resources")
        if not self._restartable:
            raise RuntimeError(self._error)

    def subscribe(self):
        with self._cv:
            if self._state not in ("starting", "running"):
                raise RuntimeError("Detection is not active")
            self._next_token += 1
            self._clients.add(self._next_token)
            return self._next_token

    def unsubscribe(self, token):
        with self._cv:
            self._clients.discard(token)
            if not self._clients:
                self._jpeg = None
            self._cv.notify_all()

    def next_jpeg(self, token, last_seq, timeout=1.0):
        with self._cv:
            self._cv.wait_for(
                lambda: token not in self._clients
                or (self._jpeg is not None and self._jpeg[0] > last_seq),
                timeout=timeout,
            )
            if token not in self._clients:
                raise StopIteration
            if self._jpeg is not None and self._jpeg[0] > last_seq:
                return self._jpeg
            return None

    def _release(self, resource, name):
        # Always request an explicit clean exit: Camera reports a join timeout only
        # when __exit__ receives no active exception. Never reopen after unsafe cleanup.
        try:
            resource.__exit__(None, None, None)
        except Exception as exc:  # noqa: BLE001 - any driver cleanup failure must lock out a restart.
            with self._cv:
                self._restartable = False
                problem = f"{name} release unconfirmed: {exc}"
                self._error = f"{self._error}; {problem}" if self._error else problem
                if name == "Camera":
                    self._camera_state = "release_unconfirmed"
        else:
            if name == "Camera":
                with self._cv:
                    self._camera_state = "closed"

    def _run(self):
        with ExitStack() as resources:
            try:
                detector = A1Detector(Path(self._model)).__enter__()
                resources.callback(self._release, detector, "Model")
                with self._cv:
                    self._model_verified = True
                    if not self._stop.is_set():
                        self._camera_state = "opening"
                if not self._stop.is_set():
                    cam = Camera(self._device).__enter__()
                    resources.callback(self._release, cam, "Camera")
                    with self._cv:
                        self._active_slot = cam.latest
                    try:
                        self._detect(detector, cam)
                    finally:
                        with self._cv:
                            self._mode = cam.mode
            except Exception as exc:  # noqa: BLE001 - publish worker and native-library errors to the operator.
                with self._cv:
                    if not (self._stop.is_set() and str(exc) == _STOP_MESSAGE):
                        self._error = str(exc) or type(exc).__name__
            finally:
                with self._cv:
                    self._state = "stopping"
                    self._camera_state = "releasing" if self._active_slot is not None else "closed"
                    self._active_slot = None
                    self._end_streams()
        with self._cv:
            self._state = "error" if self._error else "idle"
            self._worker = None
            self._cv.notify_all()

    def _detect(self, detector, cam):
        seq = 0
        processed = 0
        next_encode = 0.0
        window = deque([(time.perf_counter(), 0, cam.latest.count)], maxlen=128)
        while not self._stop.is_set():
            item = cam.latest.wait_after(seq, timeout=5)
            seq = item.seq
            if self._stop.is_set():
                break
            detections, timings = detector.predict(item.image)
            now = time.perf_counter()
            delivered = cam.latest.count
            processed += 1
            window.append((now, processed, delivered))
            while len(window) > 2 and window[1][0] <= now - FPS_WINDOW_S:
                window.popleft()
            since, first_processed, first_delivered = window[0]
            elapsed = now - since
            with self._cv:
                if self._stop.is_set():
                    break
                self._metrics.update(timings, processed_frames=processed, camera_frames=delivered,
                                     detection_fps=(processed - first_processed) / elapsed,
                                     camera_fps=(delivered - first_delivered) / elapsed)
                self._detections = detections
                self._result_at = now
                self._frame_seq = seq
                self._mode = cam.mode
                self._camera_state = "open"
                self._state = "running"
                encode = bool(self._clients) and now >= next_encode
            if encode:
                next_encode = now + 1.0 / PREVIEW_FPS
                jpeg = encode_preview(item.image, detections)
                with self._cv:
                    self._metrics["encoded_frames"] += 1
                    if self._clients:
                        self._jpeg = (seq, jpeg)
                        self._cv.notify_all()
