"""Frozen YOLO appearance retrieval + independent centered-ring pixel geometry."""

import hashlib
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from .render import REFERENCE_SPECS, draw_bearing


WEIGHT_SHA256 = "6f51c78197aacda4a33be77294065a9001675fb893f56227a179731b53dbd2b0"
ROOT_WEIGHT = Path(__file__).resolve().parents[3] / "yolo26n-obb.pt"


def ring_geometry(image: np.ndarray) -> dict:
    if image.shape != (256, 256, 3) or image.dtype != np.uint8:
        return dict(reason="image_format")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    contours, hierarchy = cv2.findContours((gray < 170).astype("uint8"),
                                          cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    roots = [i for i, c in enumerate(contours)
             if hierarchy[0][i][3] == -1 and cv2.contourArea(c) > 200] if hierarchy is not None else []
    if len(roots) != 1:
        return dict(reason="instance_count", instance_count=len(roots))
    index = roots[0]
    outer = contours[index]
    (cx, cy), (width, height), _ = cv2.minAreaRect(outer)
    reading = dict(instance_count=1, center_px=[float(cx), float(cy)])
    if max(abs(cx - 128), abs(cy - 128)) > 8:
        return dict(**reading, reason="outside_pick_zone")
    area = cv2.contourArea(outer)
    circularity = 4 * np.pi * area / max(cv2.arcLength(outer, True) ** 2, 1)
    holes = [c for i, c in enumerate(contours)
             if hierarchy[0][i][3] == index and 250 < cv2.contourArea(c) < 800]
    if not (3500 < area < 5500 and .9 < width / max(height, 1) < 1.1 and
            circularity > .8 and len(holes) == 1):
        return dict(**reading, reason="ring_geometry")
    moments = cv2.moments(holes[0])
    hole_center = np.array([moments["m10"], moments["m01"]]) / moments["m00"]
    if np.linalg.norm(hole_center - (cx, cy)) > 4:
        return dict(**reading, reason="ring_geometry")
    return dict(**reading, reason="ok", circularity=float(circularity),
                hole_center_px=hole_center.tolist())


class FrozenBearingReader:
    """No native aerial-object head, training, downloads, scenario inputs or angles.

    Exactly the probe's six bearing references and cosine/max-per-face readout.
    Thresholds are design-demo constants, not calibrated real-world risk bounds.
    """

    def __init__(self, *, device: str = "cpu"):
        # Fail BEFORE constructing YOLO: a missing/wrong local file cannot download.
        if not ROOT_WEIGHT.is_file():
            raise FileNotFoundError(f"offline weight missing: {ROOT_WEIGHT}")
        digest = hashlib.sha256(ROOT_WEIGHT.read_bytes()).hexdigest()
        if digest != WEIGHT_SHA256:
            raise ValueError("root yolo26n-obb.pt differs from the approved probe")
        import torch
        import ultralytics
        from ultralytics import YOLO

        self.net = YOLO(str(ROOT_WEIGHT))
        self.net.model.eval()
        self.net.model.requires_grad_(False)
        self.settings = dict(device=device, verbose=False, save=False)
        refs = [draw_bearing(*spec) for spec in REFERENCE_SPECS]
        self.gallery = self._embeddings(refs)
        self.inferred_images = 0
        self.audit = dict(method="frozen_yolo_embedding_cosine_gallery", weight=ROOT_WEIGHT.name,
                          weight_sha256=digest, imgsz=256, similarity_min=.70, margin_min=.003,
                          angle="NOT_APPLICABLE", device=device,
                          environment=dict(torch=torch.__version__, ultralytics=ultralytics.__version__,
                                           opencv=cv2.__version__, numpy=np.__version__),
                          references=[dict(face=face, angle_for_rendering=angle, seed=seed,
                                           pixel_sha256=hashlib.sha256(image.tobytes()).hexdigest())
                                      for (face, angle, seed), image in zip(REFERENCE_SPECS, refs)])

    def _embeddings(self, images):
        vectors = np.stack([e.detach().float().cpu().numpy().ravel()
                            for e in self.net.embed(list(images), imgsz=256, **self.settings)])
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def observe(self, images: Sequence[np.ndarray]) -> list[dict]:
        if not images:
            return []
        geometry = [ring_geometry(image) for image in images]
        indices = [i for i, g in enumerate(geometry) if g["reason"] == "ok"]
        if not indices:
            return geometry
        vectors = self._embeddings([images[i] for i in indices])
        self.inferred_images += len(indices)
        for index, vector in zip(indices, vectors):
            scores = (self.gallery @ vector).reshape(2, 3).max(axis=1)
            first, second = np.argsort(scores)[::-1]
            similarity, margin = float(scores[first]), float(scores[first] - scores[second])
            geometry[index].update(face=("front", "back")[first], similarity=similarity,
                                   margin=margin, reason=("ok" if similarity >= .70 and margin >= .003
                                                         else "appearance_uncertain"))
        return geometry
