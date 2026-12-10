"""Fixed RGB station: contour class gate and directed screw head/tip baseline."""

import cv2
import numpy as np

from yolo_conveyor.orientation.traditional import TraditionalPredictor
from .control import Observation


IMAGE_SIZE = 320


def _check_rgb(rgb: np.ndarray) -> None:
    if rgb.shape != (IMAGE_SIZE, IMAGE_SIZE, 3) or rgb.dtype != np.uint8:
        raise ValueError("expected a 320 x 320 uint8 RGB frame")


class StationVision:
    def __init__(self, empty_rgb: np.ndarray):
        _check_rgb(empty_rgb)
        self.empty_rgb = empty_rgb.copy()
        self.predictor = TraditionalPredictor()

    def observe(self, rgb: np.ndarray) -> Observation:
        _check_rgb(rgb)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        background = float(np.median(gray))
        if background < 45 or background > 245:
            return Observation(None, reason="invalid_background_exposure")
        mask = (gray < background * 0.68).astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours = [contour for contour in contours if cv2.contourArea(contour) >= 80]
        if not contours:
            if int(cv2.absdiff(rgb, self.empty_rgb).max()) <= 3:
                return Observation("empty")
            return Observation(None, reason="no_clear_foreground")
        if len(contours) != 1:
            return Observation(None, reason="fragmented_or_multiple_foreground")
        contour = contours[0]
        area = cv2.contourArea(contour)
        _, sides, _ = cv2.minAreaRect(contour)
        short, long = sorted(sides)
        aspect = long / max(short, 1)
        perimeter = cv2.arcLength(contour, True)
        circularity = 4 * np.pi * area / max(perimeter ** 2, 1)
        if 900 <= area <= 2600 and aspect <= 1.2 and circularity >= 0.82:
            return Observation("wrong_part")
        if not (1100 <= area <= 2150 and 85 <= long <= 115 and 2.8 <= aspect <= 5.5):
            return Observation(None, reason="shape_outside_screw_envelope")
        candidates = self.predictor.predict(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        if len(candidates) != 1:
            return Observation("screw", reason="no_unique_directed_candidate")
        candidate = candidates[0]
        if candidate["heading_deg"] is None or candidate["rejection_reason"] is not None:
            return Observation("screw", reason=candidate["rejection_reason"] or "no_directed_angle")
        return Observation("screw", (-candidate["heading_deg"]) % 360)
