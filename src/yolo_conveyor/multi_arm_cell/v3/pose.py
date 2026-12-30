"""Multiview RGB profile fitting and guarded recovery on the I platen."""

import math
from dataclasses import replace

import cv2
import numpy as np

from yolo_conveyor.held.geometry import project
from yolo_conveyor.simulation.grasp_geometry import ray_to_plane

from ..motion import DOWN, MotionFault
from ..observation import Uncertain
from ..v2.correction import tip_on_table
from ..v2.perception import Detection, Vision, _contours, _mask, _occluded, _score
from ..v2.recipes import GEAR, GEAR_L, RECIPES, STATIONS, TRAVEL_Z
from .pose_scene import shoe_height


def _edge(contour, camera, sides, zone):
    """Search both signs and each supported incline against calibrated silhouettes."""
    if not sides:
        raise Uncertain("no clear oblique profile")
    uv, (w, h), angle = cv2.minAreaRect(contour)
    station = STATIONS[zone]
    scale = camera["K"][0, 0] / (camera["T_world_camera_cv"][2, 3] - station.z - .016)
    diameter = (max(w, h) + 1) / scale
    recipe = min((GEAR, GEAR_L), key=lambda r: abs(2 * r.radius - diameter))
    if abs(diameter - 2 * recipe.radius) > .0025 or min(w, h) / scale > .026:
        raise Uncertain("not a gear edge")
    mask = np.zeros_like(sides[0][0])
    cv2.drawContours(mask, [contour], -1, 1, -1)
    azimuth = math.radians(-angle if w < h else 90 - angle)
    fits = []
    for slope in ((0, 6, 10) if zone == "A" else (0,)):
        lean = math.radians(slope)
        z = station.z + (shoe_height(recipe.radius, lean) if slope else recipe.radius)
        center = ray_to_plane(np.add(uv, .5), camera, z)
        for heading in (azimuth, azimuth + math.pi):
            candidates = []
            for theta in np.linspace(heading - .15, heading + .15, 11):
                tangent = np.array([-math.sin(theta), math.cos(theta), 0.])
                axis = np.array([math.cos(theta) * math.cos(lean), math.sin(theta) * math.cos(lean),
                                 math.sin(lean)])
                rotation = np.column_stack((tangent, np.cross(axis, tangent), axis))
                score, pixel, _ = _score(mask, camera, recipe, center, 1.,
                                         math.ceil(.005 * scale), rotation)
                if pixel is not None:
                    candidates.append((score, rotation, ray_to_plane(pixel, camera, z)))
            if not candidates:
                continue
            top, rotation, xyz = max(candidates, key=lambda x: x[0])
            scores, rows = [], []
            for m, cal in sides:
                side, pixel, _ = _score(m, cal, recipe, xyz, 1., 3, rotation)
                scores.append(side)
                if pixel is not None:
                    rows.append(pixel[1] - project(cal, xyz)[1])
            # Free template translation can hide a wrong support height.
            # A consistent vertical residual across calibrated views is
            # evidence against that height, even with a good silhouette.
            residual = abs(round(float(np.median(rows)))) if len(rows) >= 2 else 0
            fits.append((float(.55 * top + .45 * np.mean(scores)), top, xyz, rotation[:, 2], residual))
    if not fits:
        raise Uncertain("edge profile outside field of view")
    fits.sort(key=lambda x: x[0], reverse=True)
    best = fits[0]
    plausible = [f for f in fits if best[0] - f[0] <= .03 and np.dot(best[3], f[3]) > .95]
    quality, visible, xyz, axis, _ = min(plausible, key=lambda f: (f[4], -f[0]))
    if quality < .79 or visible < .79 or any(
            best[0] - q < .012 and np.dot(axis, other) < 0 for q, _, _, other, _ in fits[1:]):
        raise Uncertain(f"ambiguous gear edge ({quality:.3f})")
    return Detection(recipe.name, "side", tuple(xyz), cv2.boundingRect(contour),
                     quality, visible, tuple(axis))


class PoseVision(Vision):
    def _associate(self, found):
        if any(p.recipe == "unknown" for p in found):
            contours = {cv2.boundingRect(c): c for c, _ in _contours(self.views["A"])}
            neighbours = [(np.array(p.xyz), p.obstacle_radius or RECIPES[p.recipe].radius)
                          for p in found]
            for i, p in enumerate(found):
                if p.recipe != "unknown":
                    continue
                sides = []
                for name in ("A_oblique", "A_reverse", "A_cross"):
                    cal = self.calibration(name)
                    if not _occluded(cal, np.array(p.xyz), neighbours):
                        mask = _mask(self.views[name] if name in self.views else self._image(name))
                        sides.append((mask, cal))
                try:
                    pose = _edge(contours[p.bbox], self.calibration("A"), sides, "A")
                    found[i] = replace(pose, occluded_views=p.occluded_views)
                except Uncertain as exc:
                    found[i] = replace(p, reason=str(exc))
        return super()._associate(found)

    def inspect(self, zone, alternate=False):
        try:
            return super().inspect(zone, alternate)
        except Uncertain:
            if zone != "I" or zone not in self.views:
                raise
            contours = list(_contours(self.views[zone]))
            if len(contours) != 1:
                raise
            sides = [self._side(name) for name in ("I_side", "I_alt")]
            return _edge(contours[0][0], self.calibration(zone), sides, zone)


def _tip_gear(motion, pose, emit):
    """Push the upper crown toward the hub, staying above the flat part."""
    station = STATIONS["I"]
    center = np.array(pose.xyz[:2])
    if np.linalg.norm(center - station.xy) > .012:
        raise Uncertain("I: insufficient room to tip")
    direction = np.array(pose.axis[:2])
    direction /= np.linalg.norm(direction)
    start = center + .030 * direction
    end = center - .013 * direction
    height = station.z + RECIPES[pose.recipe].radius * 1.68
    yield from motion.move([*start, TRAVEL_Z], stage="I_tip_approach", opening=.0055)
    yield from motion.move([*start, height], stage="I_tip_lower", linear=True)
    yield from motion.settle(.3, "I_tip_tare")
    tare = motion.arm.wrench.copy()
    peak = 0.

    def guard():
        nonlocal peak
        force = float(np.linalg.norm((motion.arm.wrench - tare)[:3]))
        if not math.isfinite(force) or force > 10.:
            raise MotionFault("I: resistance during gear recovery")
        peak = max(peak, force)

    yield from motion.move([*end, height], stage="I_tip", duration=1.6, linear=True, guard=guard)
    yield from motion.move([*end, TRAVEL_Z], stage="I_tip_withdraw", linear=True)
    yield from motion.park()
    emit("tipped", direction=direction.tolist(), peak_n=peak)


class PosePipelineMixin:
    def _feed_rotation(self, selected, rotation):
        if selected.face == "side" and RECIPES[selected.recipe].teeth:
            # Orient the held barrel perpendicular to the platen for a stable
            # release. Either symmetric jaw branch may have been selected.
            local = rotation.T @ np.array(selected.axis)
            angle = math.atan(local[2] / local[0])
            return DOWN @ cv2.Rodrigues(np.array([0., angle, 0.]))[0]
        return super()._feed_rotation(selected, rotation)

    def _feed_height(self, selected):
        if selected.face == "side" and RECIPES[selected.recipe].teeth:
            return RECIPES[selected.recipe].radius + .0003
        return super()._feed_height(selected)

    def orient(self, job):
        motion = self.arms["R2"]
        detected = yield from self.inspection.observe(motion, job, "I")
        self._claim(job, "I", detected)
        for attempt in range(2):
            if detected.pose.face != "side":
                break
            self.state(job, "TIPPING", "I")
            tip = _tip_gear if job.recipe.teeth else tip_on_table
            yield from tip(motion, detected.pose, lambda e, **kw: self.emit(e, job, **kw))
            detected = yield from self.inspection.observe(motion, job, "I")
            if detected.pose.recipe != job.recipe.name or not self.cell.supported("I"):
                raise Uncertain("I: recovery or platen support unconfirmed")
            if detected.pose.face in ("front", "back"):
                self.emit("recovered", job, frames=detected.frames, attempts=attempt + 1)
        yield from self._orient_flat(job, detected)
