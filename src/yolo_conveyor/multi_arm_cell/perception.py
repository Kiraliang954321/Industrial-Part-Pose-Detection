"""Calibrated RGB detection for a known flanged bearing and its geometric profile."""

import math

import cv2
import numpy as np

from yolo_conveyor.held.geometry import project, triangulate
from yolo_conveyor.simulation.grasp_geometry import ray_to_plane

from .config import FLANGE_RADIUS, FLANGE_WIDTH, HEIGHT, RIM_RADIUS, STATIONS
from .observation import Pose, Uncertain


def _metal(image):
    if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8 or image.std() < 3:
        raise Uncertain("image unavailable or blank")
    bright = image.max(axis=2)
    chroma = bright - image.min(axis=2)
    return ((bright > 17) & (bright < 140) & (chroma < 19)).astype(np.uint8)


def _top(image, camera, expected, support_z):
    mask = _metal(image)
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    if hierarchy is None:
        raise Uncertain("no visible annular silhouette")
    for i, (_, _, child, parent) in enumerate(hierarchy[0]):
        contour = contours[i]
        if child < 0 or parent >= 0 or len(contour) < 8:
            continue
        (u, v), (w, h), _ = cv2.fitEllipse(contour)
        outer = (w + h) / 2
        holes = [contours[j] for j, row in enumerate(hierarchy[0]) if row[3] == i]
        hole = max(holes, key=cv2.contourArea)
        inner = 2 * math.sqrt(cv2.contourArea(hole) / math.pi)
        if (min(w, h) < .87 * max(w, h) or not .24 < inner / outer < .41
                or cv2.contourArea(contour) < .89 * math.pi * w * h / 4):
            continue
        xyz = ray_to_plane((u, v), camera, support_z + HEIGHT)
        edge = project(camera, xyz + [FLANGE_RADIUS, 0, 0])
        scale = 2 * np.linalg.norm(edge - [u, v])
        if not .88 < outer / scale < 1.09 or np.linalg.norm(xyz[:2] - expected) > .024:
            continue
        hole_center, _ = cv2.minEnclosingCircle(hole)
        if np.linalg.norm(np.subtract(hole_center, (u, v))) > .085 * outer:
            continue
        candidates.append(((u, v), cv2.boundingRect(contour), hole_center, inner))
    if len(candidates) != 1:
        raise Uncertain("expected one isolated bearing with a circular bore")
    return candidates[0]


def _profile(camera, xyz, sign):
    # Image templates are projections of the public proxy recipe. No measured
    # simulator object transform, segmentation mask or depth image is used.
    camera_pose = camera["T_world_camera_cv"]
    angle = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    circle = np.column_stack((np.cos(angle), np.sin(angle)))
    outline = []
    for radius, floor, ceiling in (
        (RIM_RADIUS, -HEIGHT / 2, HEIGHT / 2 - FLANGE_WIDTH),
        (FLANGE_RADIUS, HEIGHT / 2 - FLANGE_WIDTH, HEIGHT / 2),
    ):
        ring = circle * radius
        vertices = np.vstack([np.column_stack((ring, np.full(48, sign * z))) for z in (floor, ceiling)])
        local = (vertices + xyz - camera_pose[:3, 3]) @ camera_pose[:3, :3]
        screen = local @ camera["K"].T
        polygon = np.round(screen[:, :2] / screen[:, 2:]).astype(np.int32)
        outline.append(cv2.convexHull(polygon))
    u, v, w, h = cv2.boundingRect(np.concatenate(outline))
    template = np.zeros((h, w), np.uint8)
    for polygon in outline:
        cv2.fillConvexPoly(template, polygon - [u, v], 1)
    return template, np.array([u, v])


def _match(image, camera, xyz, margin):
    mask = _metal(image)
    height, width = mask.shape
    candidates = []
    for sign in (1, -1):
        template, origin = _profile(camera, xyz, sign)
        h, w = template.shape
        x, y = origin
        x0, y0 = max(0, x - margin), max(0, y - margin)
        x1, y1 = min(width, x + w + margin), min(height, y + h + margin)
        crop = mask[y0:y1, x0:x1]
        if crop.shape[0] < h or crop.shape[1] < w:
            raise Uncertain("part profile outside the calibrated field of view")
        intersection = cv2.matchTemplate(crop, template, cv2.TM_CCORR)
        observed = cv2.matchTemplate(crop, np.ones_like(template), cv2.TM_CCORR)
        # Small black holes can appear through the bore in the oblique view.
        iou = intersection / (template.sum() + observed - intersection)
        _, score, _, (col, row) = cv2.minMaxLoc(iou)
        aligned = np.array([col + x0, row + y0])
        candidates.append((float(score), sign, project(camera, xyz) + aligned - origin,
                           (int(aligned[0]), int(aligned[1]), w, h)))
    best, second = sorted(candidates, key=lambda result: result[0], reverse=True)
    if best[0] < .78 or best[0] - second[0] < .025:
        raise Uncertain(f"ambiguous flange profile ({best[0]:.3f}, {second[0]:.3f})")
    return best


class Vision:
    """Receives image and camera-calibration callbacks only."""

    mode = "vision"

    def __init__(self, capture, calibration):
        self.capture = capture
        self.calibration = calibration
        self.views = {}

    def _image(self, name):
        image = self.capture(name)
        self.views[name] = image
        return image

    def sample(self, index, zone, expected=None):
        del index  # Job identity comes from the buffer, never from vision or simulator labels.
        self.views = {}
        if zone in ("R3_held", "D_held"):
            return self._held(zone, np.asarray(expected))
        station = STATIONS[zone]
        camera = self.calibration(zone)
        image = self._image(zone)
        center, bbox, hole, hole_size = _top(
            image, camera, expected if expected is not None else station.xy, station.z
        )
        approximate = ray_to_plane(center, camera, station.z + HEIGHT)
        approximate[2] = station.z + HEIGHT / 2
        if zone == "A":
            return Pose(tuple(approximate), "unknown", .85, bbox)
        name = f"{zone}_side"
        score, sign, _, _ = _match(self._image(name), self.calibration(name), approximate, 13)
        face_height = station.z + (HEIGHT if sign == 1 else FLANGE_WIDTH)
        xyz = ray_to_plane(center, camera, face_height)
        xyz[2] = approximate[2]
        if zone == "D":
            u, v = map(round, hole)
            radius = max(3, round(hole_size * .28))
            crop = image[v - radius:v + radius + 1, u - radius:u + radius + 1].astype(np.int16)
            copper = (crop[..., 2] - crop[..., 1] > 27) & (crop[..., 1] - crop[..., 0] > 22)
            if crop.size == 0 or copper.mean() < .42:
                raise Uncertain("D: spindle is not visible inside the bore")
        return Pose(tuple(xyz), "front" if sign == 1 else "back", score, bbox, (0., 0., float(sign)))

    def _held(self, zone, expected):
        names = [f"{zone}_{side}" for side in ("left", "right")]
        cameras = [self.calibration(name) for name in names]
        matches = [_match(self._image(name), camera, expected, 18)
                   for name, camera in zip(names, cameras)]
        a, b = matches
        if a[1] != b[1]:
            raise Uncertain("held cameras disagree about the flange")
        xyz, gap, pixel_error = triangulate(cameras[0], a[2], cameras[1], b[2])
        if gap > .00085 or pixel_error > 2.8 or np.linalg.norm(xyz - expected) > .004:
            raise Uncertain("held camera rays or displacement could not be confirmed")
        return Pose(tuple(xyz), "front" if a[1] == 1 else "back", min(a[0], b[0]), a[3], (0., 0., float(a[1])))
