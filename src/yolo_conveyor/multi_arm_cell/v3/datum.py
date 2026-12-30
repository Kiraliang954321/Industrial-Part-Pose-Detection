"""Marked manufacturing variant. Four optical references on each end face.

Only the illumination pass enables the fluorescent overprint. The estimator
receives BGR arrays and public intrinsics/extrinsics, never a simulator body.
"""

import math
import xml.etree.ElementTree as ET

import cv2
import mujoco
import numpy as np

from yolo_conveyor.held.geometry import project
from yolo_conveyor.simulation.grasp_geometry import downward_rotation

from ..observation import Uncertain
from ..scene import _camera, _vector
from ..v2.recipes import RECIPES, STATIONS

COLORS = ("1 0 0", "0 1 0", "0 0 1", "1 0 1")
HUES = (0, 60, 120, 150)


def points(recipe, side):
    radius = (recipe.bore + (recipe.bands[-1][3] if side > 0 else recipe.bands[0][2])) / 2
    return np.array([[radius, 0., 0.], [0., radius, 0.], [-radius, 0., 0.], [0., -radius, 0.]]) + [
        0., 0., side * (recipe.height / 2 + .00006)]


def mark(root, parts):
    world = root.find("worldbody")
    for i, color in enumerate(COLORS):
        ET.SubElement(root.find("asset"), "material", name=f"ink{i}", rgba=color + " 1",
                      specular="0", emission="1")
    for index, spec in enumerate(parts):
        if spec.recipe not in RECIPES:
            continue
        body = world.find(f"body[@name='stock_{index}']")
        for side in (-1, 1):
            for i, xyz in enumerate(points(RECIPES[spec.recipe], side)):
                ET.SubElement(body, "geom", type="cylinder", pos=_vector(xyz), size=".0011 .00004",
                              mass="0", contype="0", conaffinity="0", group="5", material=f"ink{i}")
    for zone in STATIONS:
        st = STATIONS[zone]
        x, y = st.xy
        for i, (dx, dy) in enumerate(((1, 0), (-1, 0), (0, 1), (0, -1))):
            dist = .49 if zone == "A" else .17
            _camera(world, f"uv_{zone}_{i}", (x + dist*dx, y + dist*dy, st.z + dist*.53),
                    (x, y, st.z + .013), 39 if zone == "A" else 30)


def illuminated(cell, screen, name):
    if screen:
        opt = screen.native.options
        old = opt.geomgroup[5]
        try:
            opt.geomgroup[5] = 1
            return screen.native.capture(name)
        finally:
            opt.geomgroup[5] = old
    cell.open_renderer()
    opt = mujoco.MjvOption()
    opt.geomgroup[5] = 1
    cell.renderer.update_scene(cell.data, camera=name, scene_option=opt)
    return cv2.cvtColor(cell.renderer.render(), cv2.COLOR_RGB2BGR)


def locate(image, camera, center, recipe):
    """Get centroids inside an RGB-selected neighbourhood, preserving winding."""
    uv = project(camera, center)
    distance = np.linalg.norm(center - camera["T_world_camera_cv"][:3, 3])
    radius = math.ceil(camera["K"][0, 0] * (recipe.radius + .004) / distance)
    x, y = np.maximum(0, np.floor(uv).astype(int) - radius)
    crop = image[y:int(uv[1])+radius, x:int(uv[0])+radius]
    if not crop.size:
        return None
    h, s, v = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    pixels = []
    for hue in HUES:
        delta = np.abs(h.astype(int) - hue)
        mask = (np.minimum(delta, 180 - delta) < 9) & (s > 170) & (v > 165)
        _, _, stats, centers = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        if len(stats) < 2:
            return None
        choice = 1 + stats[1:, 4].argmax()
        if stats[choice, 4] < 3:
            return None
        pixels.append(centers[choice] + [x+.5, y+.5])
    pixels = np.array(pixels)
    area = cv2.contourArea(pixels.astype(np.float32), oriented=True)
    if abs(area) < 30 or not cv2.isContourConvex(pixels.astype(np.float32)):
        return None
    return points(recipe, 1 if area < 0 else -1), pixels


def estimate(images, calibration, center, recipe, *, trim=True):
    views, candidates = [], []
    for name, image in images.items():
        camera = calibration(name)
        match = locate(image, camera, np.array(center), recipe)
        if match is None:
            continue
        obj, pixels = match
        transform = camera["T_world_camera_cv"]
        views.append((obj, pixels, transform, camera["K"]))
        ok, rv, tv = cv2.solvePnP(obj, pixels, camera["K"], None, flags=cv2.SOLVEPNP_IPPE)
        if ok:
            rot = transform[:3, :3] @ cv2.Rodrigues(rv)[0]
            xyz = transform[:3, :3] @ tv.ravel() + transform[:3, 3]
            if np.linalg.norm(xyz - center) < .006:
                candidates.append(np.r_[xyz, cv2.Rodrigues(rot)[0].ravel()])
    if not candidates or len(views) < 2:
        raise Uncertain("datum: fewer than two complete views")

    def errors(q):
        r = cv2.Rodrigues(q[3:])[0]
        residual = []
        for obj, pixels, transform, k in views:
            camera = (obj @ r.T + q[:3] - transform[:3, 3]) @ transform[:3, :3]
            uv = camera @ k.T
            residual.append((uv[:, :2] / uv[:, 2:] - pixels).ravel())
        return np.concatenate(residual)

    q = min(candidates, key=lambda item: np.linalg.norm(errors(item)))
    for _ in range(8):
        residual = errors(q)
        jac = np.column_stack([(errors(q + step) - residual) / 1e-6 for step in np.eye(6)*1e-6])
        update = np.linalg.lstsq(jac, -residual, rcond=None)[0]
        q += update
        if np.linalg.norm(update) < 1e-7:
            break
    rms = float(np.sqrt(np.mean(errors(q)**2)))
    if not np.isfinite(q).all() or not np.isfinite(rms) or rms > 1.5 or np.linalg.norm(q[:3]-center) > .004:
        # A specular patch or a neighbouring part may corrupt one centroid.
        # Allow one exclusion only with at least three agreeing cameras.
        if trim and len(views) >= 4:
            agreed = []
            for name in images:
                try:
                    subset = {k: v for k, v in images.items() if k != name}
                    fit = estimate(subset, calibration, center, recipe, trim=False)
                except Uncertain:
                    continue
                if fit["views"] >= 3 and fit["rms_px"] < .5:
                    agreed.append({**fit, "excluded": name})
            if len(agreed) == 1:
                return agreed[0]
        raise Uncertain("datum: inconsistent reprojection")
    rot = cv2.Rodrigues(q[3:])[0]
    return {"xyz": q[:3].tolist(), "rotation": rot.tolist(), "views": len(views), "rms_px": rms,
                "yaw_deg": math.degrees(math.atan2(rot[1, 0], rot[0, 0]))}


class DatumMixin:
    datum_capture = None

    def emit(self, event, job=None, **details):
        if self.datum_capture and event in ("observation", "selected"):
            zone = details.get("zone", "A")
            if zone in STATIONS:
                p = details["estimate"]
                names = [zone, *(f"uv_{zone}_{i}" for i in range(4))]
                images = {n: self.datum_capture(n) for n in names}
                self.datum_images = images
                try:
                    datum = estimate(images, self.inspection.source.calibration,
                                     p["xyz"], RECIPES[p["recipe"]])
                except Uncertain as exc:
                    super().emit("datum_unavailable", job, zone=zone, reason=str(exc))
                    if zone in ("B", "C") or zone.startswith("D") or p["face"] == "front":
                        raise
                else:
                    self.datums[job.name] = datum
                    super().emit("datum", job, zone=zone, **datum)
                    if ((zone == "B" or zone.startswith("D"))
                            and (abs(datum["yaw_deg"]) > 5 or datum["rotation"][2][2] < .99)):
                        raise Uncertain(f"{zone}: absolute datum outside tolerance")
        super().emit(event, job, **details)

    def _index_and_place(self, job, pose):
        if self.datum_capture:
            motion = self.arms["R2"]
            for _ in range(7):
                yaw = self.datums[job.name]["yaw_deg"]
                if abs(yaw) <= 1.5:
                    break
                correction = math.radians(max(-35., min(35., yaw)))
                self.emit("absolute_index", job, correction_rad=-correction)
                pose = yield from self._at_c(job, downward_rotation(math.pi/2 - correction))
                if pose.face != "front":
                    raise Uncertain("C: datum face lost")
                yield from motion.pick(pose.xyz, job.recipe, "C")
                self.state(job, "TRANSFER", "R2")
            if abs(self.datums[job.name]["yaw_deg"]) > 1.5:
                raise Uncertain("C: absolute indexing limit")
        yield from super()._index_and_place(job, pose)
