"""Continuous capture with one latest-frame slot, not an accumulating queue."""
from dataclasses import dataclass
import threading
import time

import cv2
import numpy as np


@dataclass(frozen=True)
class Frame:
    seq: int
    delivered_at: float
    image: np.ndarray


class LatestFrame:
    def __init__(self):
        self._cv = threading.Condition()
        self._latest = None
        self._seq = 0
        self._error = None

    def publish(self, image, delivered_at):
        with self._cv:
            if self._error is not None:
                return
            self._seq += 1
            self._latest = Frame(self._seq, delivered_at, image)
            self._cv.notify_all()

    @property
    def count(self):
        with self._cv:
            return self._seq

    def fail(self, message):
        with self._cv:
            if self._error is None:
                self._error = str(message)
            self._cv.notify_all()

    def wait_after(self, seq, timeout):
        with self._cv:
            ready = self._cv.wait_for(
                lambda: self._error is not None or self._seq > seq, timeout)
            if self._error is not None:
                raise RuntimeError(self._error)
            if not ready:
                raise TimeoutError("No fresh camera frame")
            return self._latest


class Camera:
    def __init__(self, device, width=1920, height=1080, fps=30):
        self.device = device
        self.width, self.height, self.fps = width, height, fps
        self.latest = LatestFrame()
        self.mode = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._capture, daemon=True, name="edge-camera")

    def _capture(self):
        cap = None
        try:
            cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
            if not cap.isOpened():
                raise RuntimeError("Cannot open V4L2 camera")
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_FPS, self.fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            code = int(cap.get(cv2.CAP_PROP_FOURCC))
            self.mode = {
                "fourcc": "".join(chr((code >> (8 * i)) & 255) for i in range(4)),
                "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                "reported_fps": float(cap.get(cv2.CAP_PROP_FPS)),
            }
            if (self.mode["fourcc"] != "MJPG"
                    or (self.mode["width"], self.mode["height"]) != (self.width, self.height)
                    or abs(self.mode["reported_fps"] - self.fps) > 1):
                raise RuntimeError(f"Unexpected negotiated camera mode: {self.mode}")
            while not self._stop.is_set():
                ok, image = cap.read()
                ts = time.monotonic()
                if not ok or image is None or image.shape != (self.height, self.width, 3):
                    raise RuntimeError("Camera read failed or frame shape changed")
                self.latest.publish(image, ts)
        except Exception as exc:
            self.latest.fail(exc)
        finally:
            if cap is not None:
                cap.release()
            self.latest.fail("Camera capture stopped")

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=5)
        if self._thread.is_alive() and exc[0] is None:
            raise RuntimeError("Camera worker did not stop within five seconds")
