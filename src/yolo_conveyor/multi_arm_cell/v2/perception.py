"""Calibrated RGB contours and profile matching. No simulation handles or scene labels."""

import math
from dataclasses import dataclass, replace

import cv2
import numpy as np

from yolo_conveyor.held.geometry import project, triangulate
from yolo_conveyor.simulation.grasp_geometry import ray_to_plane

from ..observation import Uncertain
from .recipes import BEARING, RECIPES, STATIONS, TRAY_HALF


@dataclass(frozen=True)
class Detection:
    recipe: str
    face: str
    xyz: tuple[float, ...]
    bbox: tuple[int, ...]
    quality: float
    visible: float
    axis: tuple[float, ...] | None
    track: int | None = None
    clearance: float | None = None
    reason: str | None = None
    tooth_phase_rad: float | None = None
    obstacle_radius: float | None = None
    occluded_views: tuple[str, ...] = ()

    @property
    def pickable(self):
        return self.recipe in RECIPES and self.reason is None


def _mask(bgr):
    if bgr.ndim != 3 or bgr.dtype != np.uint8 or bgr.shape[2] != 3 or bgr.std() < 3:
        raise Uncertain("missing or blank RGB image")
    low, high = bgr.min(axis=2), bgr.max(axis=2)
    # Normalize saturation so a dark patch of tabletop cannot join the
    # underside of a held part in an oblique view.
    metal = ((high > 4) & (high < 133) & (high - low < .135 * high + 1)).astype(np.uint8)
    return cv2.morphologyEx(metal, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))


def _outline(recipe, camera, center, sign, rotation=None):
    """Project the public axial cross sections into an oblique RGB camera."""
    extrinsic = camera["T_world_camera_cv"]
    angles = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    ring = np.column_stack((np.cos(angles), np.sin(angles)))
    polygons = []
    for floor, ceiling, r0, r1, _ in recipe.bands:
        crown = .00085 if r0 != r1 else 0.
        vertices = np.vstack([
            np.column_stack((ring * (radius + crown), np.full(len(ring), z * sign)))
            for z, radius in ((floor, r0), (ceiling, r1))
        ])
        if rotation is not None:
            vertices = vertices @ rotation.T
        local = (vertices + center - extrinsic[:3, 3]) @ extrinsic[:3, :3]
        projected = local @ camera["K"].T
        uv = np.rint(projected[:, :2] / projected[:, 2:] - .5).astype(np.int32)
        polygons.append(cv2.convexHull(uv))
    u, v, w, h = cv2.boundingRect(np.concatenate(polygons))
    template = np.zeros((h, w), np.uint8)
    for polygon in polygons:
        cv2.fillConvexPoly(template, polygon - [u, v], 1)
    return template, np.array([u, v])


def _score(mask, camera, recipe, center, sign, margin, rotation=None):
    template, origin = _outline(recipe, camera, center, sign, rotation)
    h, w = template.shape
    x, y = origin
    x0, y0 = max(0, x - margin), max(0, y - margin)
    crop = mask[y0:y + h + margin, x0:x + w + margin]
    if crop.shape[0] < h or crop.shape[1] < w:
        return 0., None, None
    intersection = cv2.matchTemplate(crop, template, cv2.TM_CCORR)
    area = cv2.matchTemplate(crop, np.ones_like(template), cv2.TM_CCORR)
    iou = intersection / (template.sum() + area - intersection)
    _, score, _, (col, row) = cv2.minMaxLoc(iou)
    aligned = np.array([col + x0, row + y0])
    pixel = project(camera, center) + aligned - origin
    return float(score), pixel, (int(aligned[0]), int(aligned[1]), w, h)


def _standing(contour, camera, station, sides):
    """Fit the two-rim resting geometry, including the flange side ambiguity."""
    uv, (width, height), angle = cv2.minAreaRect(contour)
    z_low, z_high, radius, _, _ = BEARING.bands[0]
    tilt = math.atan2(z_high - z_low, BEARING.radius - radius)
    z = station.z + math.sin(tilt) * radius - math.cos(tilt) * z_low
    center = ray_to_plane(np.add(uv, .5), camera, z)
    scale = camera["K"][0, 0] / (camera["T_world_camera_cv"][2, 3] - z)
    if (cv2.contourArea(contour) > .915 * width * height
            or abs(max(width, height) / scale - 2 * BEARING.radius) > .002
            or not .009 < min(width, height) / scale < .021):
        raise Uncertain("unknown edge profile")
    mask = np.zeros((int(camera["K"][1, 2] * 2), int(camera["K"][0, 2] * 2)), np.uint8)
    cv2.drawContours(mask, [contour], -1, 1, -1)
    normal = math.radians(-angle if width < height else 90 - angle)
    candidates = []
    for phi in (normal, normal + math.pi):
        matches = []
        for theta in np.linspace(phi - .20, phi + .20, 17):
            horizontal = np.array([math.cos(theta), math.sin(theta), 0.])
            axis = math.sin(tilt) * horizontal + [0., 0., math.cos(tilt)]
            tangent = np.array([-horizontal[1], horizontal[0], 0.])
            rotation = np.column_stack((tangent, np.cross(axis, tangent), axis))
            score, pixel, _ = _score(mask, camera, BEARING, center, 1., math.ceil(.004 * scale), rotation)
            if pixel is not None:
                matches.append((score, rotation, ray_to_plane(pixel, camera, z)))
        if matches:
            score, rotation, xyz = max(matches, key=lambda m: m[0])
            side = max(_score(m, cal, BEARING, xyz, 1., 8, rotation)[0] for m, cal in sides)
            candidates.append((.6 * score + .4 * side, score, xyz, rotation[:, 2]))
    if len(candidates) != 2:
        raise Uncertain("incomplete standing profile")
    best, second = sorted(candidates, key=lambda c: c[0], reverse=True)
    quality, coverage, xyz, axis = best
    if quality < .845 or coverage < .86 or quality - second[0] < .009:
        raise Uncertain(f"ambiguous standing part ({quality:.3f}, {second[0]:.3f})")
    return Detection(BEARING.name, "side", tuple(xyz), cv2.boundingRect(contour),
                     quality, coverage, tuple(axis))


def _classify(contour, hole, camera, z):
    (u, v), (a, b), _ = cv2.fitEllipse(contour)
    center = np.array([u + .5, v + .5])
    diameter = (a + b) / 2
    inner = 2 * math.sqrt(cv2.contourArea(hole) / math.pi)
    bore_xy, _ = cv2.minEnclosingCircle(hole)
    visible = min(1., cv2.contourArea(contour) / (math.pi * a * b / 4))
    if (min(a, b) < .89 * max(a, b) or not .20 < inner / diameter < .41
            or visible < .91 or np.linalg.norm(center - bore_xy) > .115 * diameter):
        raise Uncertain("occluded or inconsistent circular rim / bore")
    mm = 1000 * (camera["T_world_camera_cv"][2, 3] - z - .008) / camera["K"][0, 0]
    outer_mm = (diameter + 1) * mm
    recipe = min(RECIPES.values(), key=lambda r: abs(outer_mm - 2000 * r.radius))
    if abs(outer_mm - 2000 * recipe.radius) > 1.8:
        raise Uncertain("diameter outside the recipe registry")
    return recipe, center, visible, bore_xy, inner


def _in_plane(camera, center, z, recipe, sign):
    # The widest band determines the measured ellipse centre under perspective.
    band = max(recipe.bands, key=lambda b: max(b[2:4]))
    mid = z + recipe.height / 2
    xyz = ray_to_plane(center, camera, mid + sign * (band[0] + band[1]) / 2)
    xyz[2] = mid
    return xyz


def _teeth(image, camera, center, recipe):
    # Periodic contrast at the crown lip separates a toothed face from a
    # plain hub. The phase is observable modulo one tooth pitch only.
    theta = np.linspace(0., 2 * math.pi, 360, endpoint=False)
    _, z, _, outer, _ = recipe.bands[-1]
    eye = camera["T_world_camera_cv"][:3, 3]
    k = camera["K"]
    scale = k[0, 0] / (eye[2] - center[2] - z)
    radii = outer + np.linspace(.0001, .001, 5)[:, None]
    u = (center[0] - eye[0] + radii * np.cos(theta)) * scale + k[0, 2] - .5
    v = -(center[1] - eye[1] + radii * np.sin(theta)) * scale + k[1, 2] - .5
    rows = cv2.remap(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), u.astype("f"), v.astype("f"),
                     cv2.INTER_LINEAR)
    harmonic = np.mean(rows * np.exp(-1j * recipe.teeth * theta))
    return abs(harmonic), float(-np.angle(harmonic) / recipe.teeth)


def _part(image, contour, hole, camera, station, sides, loading):
    recipe, center, visible, bore, inner = _classify(contour, hole, camera, station.z)
    results = []
    for sign in (1., -1.):
        xyz = _in_plane(camera, center, station.z, recipe, sign)
        scores = [_score(mask, cal, recipe, xyz, sign, 4 if loading else 13)[0]
                  for mask, cal in sides]
        results.append((float(np.mean(scores)), sign, xyz))
    best, other = sorted(results, key=lambda r: r[0], reverse=True)
    score, sign, xyz = best
    phase = None
    if recipe.teeth:
        contrast, angle = _teeth(image, camera, results[0][2], recipe)
        if .42 < contrast < 1.1:
            raise Uncertain("ambiguous tooth contrast")
        selected, alternative = (results if contrast >= 1.1 else results[::-1])
        score, sign, xyz = selected
        if score < alternative[0] - .012:
            raise Uncertain("hub and tooth observations disagree")
        if sign > 0:
            phase = angle
    elif score - other[0] < (.012 if loading else .024):
        raise Uncertain(f"ambiguous {recipe.name} profile ({score:.3f}, {other[0]:.3f})")
    if score < (.75 if loading else .84):
        raise Uncertain(f"poor {recipe.name} silhouette ({score:.3f})")
    detection = Detection(recipe.name, "front" if sign > 0 else "back", tuple(xyz),
                          cv2.boundingRect(contour), score, visible, (0., 0., sign),
                          tooth_phase_rad=phase)
    return detection, bore, inner


def _contours(image):
    mask = _mask(image)
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hierarchy is None:
        return
    for i, row in enumerate(hierarchy[0]):
        contour = contours[i]
        if row[3] >= 0 or len(contour) < 10 or cv2.contourArea(contour) < 260:
            continue
        holes = [contours[j] for j in np.flatnonzero(hierarchy[0, :, 3] == i)]
        yield contour, max(holes, key=cv2.contourArea, default=None)


def _supply(image, contour, hole, camera, station, sides):
    if not sides:
        raise Uncertain("all oblique views occluded")
    if hole is None or cv2.contourArea(hole) < .035 * cv2.contourArea(contour):
        return _standing(contour, camera, station, sides)
    return _part(image, contour, hole, camera, station, sides, True)[0]


def _occluded(calibration, center, neighbours):
    """Reject oblique lines of sight obscured by a nearer top-view component."""
    extrinsic = calibration["T_world_camera_cv"]
    origin = extrinsic[:3, 3]
    forward = extrinsic[:3, 2]
    depth = (center - origin) @ forward
    uv = project(calibration, center)
    for point, radius in neighbours:
        distance = (point - origin) @ forward
        if distance >= depth - .006:
            continue
        projected = calibration["K"][0, 0] * (radius + .010) / distance
        if np.linalg.norm(project(calibration, point) - uv) < projected:
            return True
    return False


def _spindle(image, hole, diameter):
    u, v = map(round, hole)
    r = max(3, round(diameter * .28))
    crop = image[v - r:v + r + 1, u - r:u + r + 1].astype(np.int16)
    copper = (crop[..., 2] - crop[..., 1] > 27) & (crop[..., 1] - crop[..., 0] > 22)
    if not crop.size or copper.mean() < .42:
        raise Uncertain("spindle not visible in the bore")


class Vision:
    """Only BGR frames, pinned calibrations and the encoder TCP enter this API."""

    def __init__(self, capture, calibration):
        self.capture = capture
        self.calibration = calibration
        self.views = {}
        self.previous = []
        self.next_track = 1

    def _image(self, view):
        self.views[view] = self.capture(view)
        return self.views[view]

    def _side(self, view):
        return _mask(self._image(view)), self.calibration(view)

    def scan(self):
        self.views = {}
        station = STATIONS["A"]
        camera = self.calibration("A")
        image = self._image("A")
        views = {name: self._side(name) for name in ("A_oblique", "A_reverse")}
        components = []
        depth = camera["T_world_camera_cv"][2, 3] - station.z
        for contour, hole in _contours(image):
            center, pixel_radius = cv2.minEnclosingCircle(contour)
            approx = ray_to_plane(center, camera, station.z + .009)
            if np.any(abs(approx[:2] - station.xy) > np.add(TRAY_HALF, .014)):
                continue
            bound = pixel_radius * depth / camera["K"][0, 0] + .002
            components.append((contour, hole, approx, bound))
        neighbours = [(xyz, r) for _, _, xyz, r in components]
        found = []
        cross = None
        for contour, hole, approx, bound in components:
            hidden = tuple(name for name, (_, cal) in views.items() if _occluded(cal, approx, neighbours))
            sides = [view for name, view in views.items() if name not in hidden]
            try:
                detection = _supply(image, contour, hole, camera, station, sides)
            except Uncertain as exc:
                if cross is None:
                    cross = self._side("A_cross")
                try:
                    if _occluded(cross[1], approx, neighbours):
                        raise Uncertain("cross view occluded")
                    detection = _supply(image, contour, hole, camera, station, [cross])
                except Uncertain:
                    detection = Detection("unknown", "uncertain", tuple(approx), cv2.boundingRect(contour),
                                          0., 0., None, reason=str(exc), obstacle_radius=bound)
            found.append(replace(detection, occluded_views=hidden))
        return self._associate(found)

    def _associate(self, found):
        available = self.previous.copy()
        updated = []
        for p in found:
            near = [q for q in available if np.linalg.norm(np.subtract(q.xyz[:2], p.xyz[:2])) < .004]
            if len(near) == 1:
                track = near[0].track
                available.remove(near[0])
            else:
                track = self.next_track
                self.next_track += 1
            gap = math.inf
            if p.pickable:
                for q in found:
                    if q is p:
                        continue
                    radius = RECIPES[q.recipe].radius if q.pickable else q.obstacle_radius
                    delta = np.abs(np.subtract(q.xyz[:2], p.xyz[:2]))
                    sweep = RECIPES[p.recipe].opening + .008
                    # Flat parts use X-closing jaws. A close neighbour along Y
                    # need not prevent a safe pick; rotating jaws use a disk.
                    if p.face == "side":
                        clearance = np.linalg.norm(delta) - sweep - .002
                    else:
                        clearance = np.linalg.norm(np.maximum(delta - [sweep, .011], 0.))
                    gap = min(gap, clearance - radius)
            reason = "neighbour in jaw sweep" if gap < .002 else p.reason
            updated.append(replace(p, track=track, clearance=gap if math.isfinite(gap) else None,
                                   reason=reason))
        self.previous = updated
        return updated

    def inspect(self, zone, alternate=False):
        self.views = {}
        camera = self.calibration(zone)
        station = STATIONS[zone]
        image = self._image(zone)
        sides = [self._side(f"{zone}_alt" if alternate else f"{zone}_side")]
        located = []
        for contour, hole in _contours(image):
            if hole is None or cv2.contourArea(hole) < .035 * cv2.contourArea(contour):
                if zone == "I":
                    located.append(_standing(contour, camera, station, sides))
                continue
            detection, bore, inner = _part(image, contour, hole, camera, station, sides, False)
            if np.linalg.norm(np.subtract(detection.xyz[:2], station.xy)) < .030:
                if zone.startswith("D"):
                    _spindle(image, bore, inner)
                located.append(detection)
        if len(located) != 1:
            raise Uncertain(f"{zone}: expected a single visible part and bore")
        return located[0]

    def held(self, zone, expected, recipe):
        self.views, cameras, masks = {}, [], []
        for view in ("left", "right"):
            name = f"{zone}_held_{view}"
            mask, camera = self._side(name)
            # The shaded Panda pedestal can enter the right-hand crop.
            # Retain the darker alloy and refit perspective after triangulation.
            masks.append(mask & (self.views[name].max(axis=2) < 80))
            cameras.append(camera)
        xyz = expected
        for iteration in range(2):
            matches = []
            for mask, camera in zip(masks, cameras):
                front = _score(mask, camera, recipe, xyz, 1., 23)
                back = _score(mask, camera, recipe, xyz, -1., 23)
                if front[0] < .73 or front[0] - back[0] < .018:
                    raise Uncertain(f"{zone} held profile ({front[0]:.3f}, {back[0]:.3f})")
                matches.append(front)
            a, b = matches
            try:
                refined, gap, error = triangulate(cameras[0], a[1], cameras[1], b[1])
            except ValueError as exc:
                raise Uncertain(f"{zone}: {exc}") from exc
            if (gap > .00085 or error > 2.8 or np.linalg.norm(refined - expected) > .004
                    or (iteration and np.linalg.norm(refined - xyz) > .0008)):
                raise Uncertain(f"{zone}: inconsistent held camera rays or displacement")
            xyz = refined
            if np.linalg.norm(xyz - expected) < .002:
                break
        return Detection(recipe.name, "front", tuple(xyz), a[2], min(a[0], b[0]),
                         min(a[0], b[0]), (0., 0., 1.))
