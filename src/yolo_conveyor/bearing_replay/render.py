"""The approved probe's bearing renderer, shared by references and replay fixtures.

Synthetic asymmetric stepped ring only; this is not a physical bearing photograph.
"""

import cv2
import numpy as np


REFERENCE_SPECS = tuple((face, angle, 50 + i * 3 + j)
                        for i, face in enumerate(("front", "back"))
                        for j, angle in enumerate((-40, 0, 40)))


def draw_bearing(face: str, angle: float, seed: int) -> np.ndarray:
    if face not in ("front", "back"):
        raise ValueError("unknown reference/fixture face")
    rng = np.random.default_rng(seed)
    image = np.full((256, 256, 3), 224, np.uint8)
    cv2.circle(image, (128, 128), 39, (82, 85, 88), -1)
    cv2.circle(image, (128, 128), 32,
               (150, 153, 156) if face == "front" else (87, 90, 93), -1)
    if face == "front":
        cv2.circle(image, (128, 128), 24, (65, 68, 70), 3)
    cv2.circle(image, (128, 128), 12, (224, 224, 224), -1)
    transform = cv2.getRotationMatrix2D((128, 128), angle, 1.0)
    image = cv2.warpAffine(image, transform, (256, 256), borderValue=(224, 224, 224))
    return np.clip(image.astype(float) + rng.uniform(-3, 3) +
                   rng.normal(0, 1.2, image.shape), 0, 255).astype(np.uint8)
