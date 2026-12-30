"""Profile-camera measurements for the inclined cradle and layered bearing stock."""

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np

from yolo_conveyor.held.geometry import project
from yolo_conveyor.simulation.grasp_geometry import ray_to_plane

from ..motion import DOWN
from ..observation import Uncertain
from ..v2.inspection import Inspection
from ..v2.perception import Detection, Vision, _contours, _score
from ..v2.recipes import BEARING, GEAR, GEAR_L, RECIPES, TABLE_Z
from .assembly import DOG_HEIGHT, DOG_RADIUS
from .datum import estimate as estimate_datum
from .pose import PoseVision


@dataclass(frozen=True)
class ProfileDetection(Detection):
    layers: int = 0
    tilt_deg: float = 0.


def _profile_recipe(recipe):
    # A side silhouette includes the contact dogs below the handling band.
    z = recipe.bands[1][0]
    radius = DOG_RADIUS[recipe.name] + .00065
    return replace(recipe, bands=(*recipe.bands, (z - DOG_HEIGHT, z, radius, radius, 0.)))


def _cradle(contour, camera, mask, side):
    box = cv2.boundingRect(contour)
    u, v, w, h = box
    depth = camera["T_world_camera_cv"][2, 3] - TABLE_Z - .030
    diameter = w * depth / camera["K"][0, 0]
    recipe = min((GEAR, GEAR_L), key=lambda r: abs(diameter - 2 * r.radius))
    if abs(diameter - 2 * recipe.radius) > .0015:
        raise Uncertain("cradle: inconsistent transverse diameter")
    x = ray_to_plane((u + w / 2, v + h / 2), camera, TABLE_Z + .030)[0]
    eye = side["T_world_camera_cv"][:3, 3]
    k = side["K"]
    scale = (eye[0] - x) / k[0, 0]

    def unproject(uv):
        return np.array([x, eye[1] + (uv[0] - k[0, 2]) * scale,
                         eye[2] - (uv[1] - k[1, 2]) * scale])

    # Remove the dark edge below the tabletop before fitting the profile.
    mask = mask.copy()
    mask[round(k[1, 2] + (eye[2] - TABLE_Z - .003) / scale):] = 0
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        raise Uncertain("cradle: no side view")
    col, row, width, height = cv2.boundingRect(max(contours, key=cv2.contourArea))
    center = unproject((col + width / 2, row + height / 2))
    shape = _profile_recipe(recipe)

    def fit(angle):
        rotation = cv2.Rodrigues(np.array([math.radians(angle), 0., 0.]))[0]
        score, uv, _ = _score(mask, side, shape, center, 1., 20, rotation)
        return score, angle, uv, rotation

    coarse = max((fit(i) for i in range(0, 91, 5)), key=lambda r: r[0])
    lo, hi = max(0, coarse[1] - 5), min(90, coarse[1] + 5)
    fine = [fit(a) for a in np.arange(lo, hi + .25, .25)]
    best = max(range(len(fine)), key=lambda i: fine[i][0])
    # Sub-grid interpolation across the local silhouette correlation peak.
    angle = fine[best][1]
    if 0 < best < len(fine) - 1:
        a, b, c = (item[0] for item in fine[best - 1:best + 2])
        if a + c < 2 * b:
            angle += .125 * (a - c) / (a + c - 2 * b)
    score, _, uv, rotation = fit(angle)
    if score < .89 or uv is None:
        raise Uncertain(f"cradle: poor profile ({score:.3f})")
    xyz = unproject(uv)
    if np.linalg.norm(project(camera, xyz) - [u + w / 2, v + h / 2]) > 9:
        raise Uncertain("cradle: inconsistent cross-camera center")
    return ProfileDetection(recipe.name, "front" if angle < 15 else "side", tuple(xyz),
                            box, score, score, tuple(rotation[:, 2]), tilt_deg=float(angle))


def _tower(contour, camera, mask, side):
    box = cv2.boundingRect(contour)
    u, v, w, h = box
    eye = side["T_world_camera_cv"][:3, 3]
    candidates = []
    for layers in range(1, 4):
        base = TABLE_Z + BEARING.height * (layers - 1)
        near = camera["T_world_camera_cv"][2, 3] - base - .008
        diameter = (w + h) / 2 * near / camera["K"][0, 0]
        recipe = GEAR if diameter > .028 else BEARING
        z = base + recipe.height / 2
        metres_per_px = (camera["T_world_camera_cv"][2, 3] - z) / camera["K"][0, 0]
        if any(abs(d * metres_per_px - 2 * recipe.radius) > .002 for d in (w, h)):
            continue
        xyz = ray_to_plane([u + w / 2, v + h / 2], camera, z)
        scale = side["K"][0, 0] / (eye[0] - xyz[0])
        col, row = project(side, xyz + [0., 0., recipe.height / 2])
        rows = np.rint(row + np.array([-.002, .0015, .007]) * scale).astype(int)
        left, right = int(col - .017 * scale), int(col + .017 * scale)
        if left < 0 or right > mask.shape[1] or min(rows) < 1 or max(rows) >= mask.shape[0] - 1:
            continue
        rim = np.array([mask[r - 1:r + 2, left:right].sum(axis=1).mean() / scale for r in rows])
        if rim[0] > .002 or min(rim[1:]) < .020:
            continue
        if recipe.teeth:
            face = "front"
            expected = np.array([0., .0248, .030])
        else:
            face = "front" if rim[1] > .0243 else "back"
            expected = np.array([0., .026 if face == "front" else .0226, .0226])
        quality = 1. - float(abs(expected - rim).max() / .026)
        if quality < (.89 if recipe.teeth else .94):
            continue
        candidates.append(ProfileDetection(recipe.name, face, tuple(xyz), box, quality, quality,
                                           (0., 0., 1. if face == "front" else -1.), layers=layers))
    if len(candidates) != 1:
        raise Uncertain("stack: top surface or flange unresolved")
    return candidates[0]


class AdvancedVision(PoseVision):
    datum_capture = None

    def __init__(self, capture, calibration, scenario):
        super().__init__(capture, calibration)
        self.scenario = scenario

    def _marked_cradle(self, contour, camera, mask, side):
        box = cv2.boundingRect(contour)
        u, v, w, h = box
        eye = side["T_world_camera_cv"][:3, 3]
        k = side["K"]
        point = ray_to_plane([u + w / 2, v + h / 2], camera, TABLE_Z + .030)
        scale = (eye[0] - point[0]) / k[0, 0]
        end = round(k[1, 2] + (eye[2] - TABLE_Z - .003) / scale)
        contours, _ = cv2.findContours(mask[:end], cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not contours:
            raise Uncertain("cradle: missing height observation")
        _, row, _, height = cv2.boundingRect(max(contours, key=cv2.contourArea))
        point[2] = eye[2] - (row + height / 2 - k[1, 2]) * scale
        diameter = (max(cv2.minAreaRect(contour)[1]) + 1) * (
            camera["T_world_camera_cv"][2, 3] - point[2]) / camera["K"][0, 0]
        recipe = min((GEAR, GEAR_L), key=lambda r: abs(diameter - 2 * r.radius))
        if abs(diameter - recipe.radius * 2) > .002:
            raise Uncertain("cradle: unknown marked geometry")
        images = {n: self.datum_capture(n) for n in ("A", "uv_A_0", "uv_A_1", "uv_A_2", "uv_A_3")}
        self.views.update({f"code_{n}": image for n, image in images.items()})
        datum = estimate_datum(images, self.calibration, point, recipe)
        axis = np.array(datum["rotation"])[:, 2]
        angle = math.degrees(math.acos(np.clip(axis[2], -1., 1.)))
        if datum["views"] < 2:
            raise Uncertain("cradle: contradictory or insufficient marked views")
        face = "front" if angle < 15 else "back" if angle > 165 else "side"
        return ProfileDetection(recipe.name, face, tuple(datum["xyz"]),
                                box, 1 / (1 + datum["rms_px"]), datum["views"] / len(images),
                                tuple(axis), tilt_deg=float(angle))

    def scan(self):
        self.views = {}
        top = self._image("A")
        camera = self.calibration("A")
        mask, side = self._side("A_profile")
        contours = list(_contours(top))
        if self.scenario == "incline" and len(contours) > 1:
            raise Uncertain("cradle: ambiguous occupancy")
        estimate = _cradle if self.scenario == "incline" else _tower
        if self.scenario == "incline" and self.datum_capture:
            estimate = self._marked_cradle
        found = [estimate(c, camera, mask, side) for c, _ in contours]
        # A newly exposed layer at the same XY is a different workpiece.
        self.previous = [p for p in self.previous if any(
            np.linalg.norm(np.subtract(p.xyz, q.xyz)) < .004 for q in found)]
        return Vision._associate(self, found)


class LayerInspection(Inspection):
    def rescan(self, job, selected, before):
        if getattr(selected, "layers", 0) < 2:
            return super().rescan(job, selected, before)
        after = self._capture(job, "A_after", self.source.scan)
        lower = [p for p in after if np.linalg.norm(np.subtract(p.xyz[:2], selected.xyz[:2])) < .002]
        step = (RECIPES[selected.recipe].height + BEARING.height) / 2
        if (len(lower) != 1 or lower[0].layers != selected.layers - 1
                or abs(selected.xyz[2] - lower[0].xyz[2] - step) > .001
                or lower[0].track in {p.track for p in before} or len(before) != len(after)):
            raise Uncertain("stack: wrong number of layers removed or column shifted")
        remaining = {p.track: p for p in after}
        for p in before:
            if p.track == selected.track:
                continue
            if p.track not in remaining or np.linalg.norm(np.subtract(
                    remaining[p.track].xyz, p.xyz)) > .002:
                raise Uncertain("stack: adjacent column changed")
        self.emit("rescanned", job, track=selected.track, remaining=sorted(remaining),
                  revealed=lower[0].track, layers=lower[0].layers)


class AdvancedPipelineMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.inspection = LayerInspection(self.inspection.source, self.emit)

    def _feed_height(self, selected):
        if not isinstance(selected, ProfileDetection):
            return super()._feed_height(selected)
        if selected.layers:
            return RECIPES[selected.recipe].height / 2
        if 70 <= selected.tilt_deg <= 110:
            return super()._feed_height(selected)
        angle = math.radians(selected.tilt_deg)
        return max(r * math.sin(angle) - z * math.cos(angle)
                   for low, high, r0, r1, _ in _profile_recipe(RECIPES[selected.recipe]).bands
                   for r, z in ((r0, low), (r1, high))) + .0004

    def _feed_rotation(self, selected, rotation):
        if isinstance(selected, ProfileDetection) and not 70 <= selected.tilt_deg <= 110:
            return DOWN
        return super()._feed_rotation(selected, rotation)
