"""Fixed-B stereo handover, optical re-indexing at C and R2 dog coupling at B."""

from copy import deepcopy
from dataclasses import replace
import math
import xml.etree.ElementTree as ET

import numpy as np

from ..motion import MotionFault
from ..observation import Uncertain
from ..scene import _camera, _vector
from ..v2.assembly import insert, offset_in_tool
from ..v2.correction import aligned, index_rotation
from ..v2.inspection import consistent
from ..v2.perception import _classify, _contours, _spindle
from ..v2.recipes import HOLD_HEIGHT, RECIPES, SEGMENTS, SHAFT_HEIGHT, STATIONS, TRAVEL_Z
from ..v3.assembly import DOG_HEIGHT, DOG_RADIUS, LocatorGuard, PHASE_LIMIT_DEG, _quat
from .direct import SITE
from .optics import StereoCell, StereoTrial

INDEX_LIMIT = 1.5


class GearCell(StereoCell):
    def __init__(self, assets, parts, seed, *, half_pitch=False):
        self.half_pitch = half_pitch
        super().__init__(assets, parts, seed)

    def build_xml(self, parts, rng, shaft_offset):
        if len(parts) != 1 or parts[0].recipe not in DOG_RADIUS or shaft_offset:
            raise ValueError("requires one gear and a fixed concentric fixture")
        root = ET.fromstring(super().build_xml(parts, rng, shaft_offset))
        root.set("model", "MAC-V4-gears")
        world = root.find("worldbody")
        # Rotate only the B locator pair and its rail. All original fixtures stay fixed.
        recipe = RECIPES[parts[0].recipe]
        origin = STATIONS[recipe.fixture]
        delta = np.subtract([*SITE.xy, SITE.z], [*origin.xy, origin.z])
        angle = math.pi / recipe.teeth if self.half_pitch else 0.
        c, s = math.cos(angle), math.sin(angle)
        for fmt in ("shaft_{}", "rail_{}", "pin_{}_0", "pin_{}_1"):
            geom = deepcopy(world.find(f"geom[@name='{fmt.format(recipe.fixture)}']"))
            geom.set("name", fmt.format("B"))
            point = np.fromstring(geom.get("pos"), sep=" ") + delta
            if fmt.startswith(("pin", "rail")):
                point[:2] = SITE.xy + np.array([[c, -s], [s, c]]) @ (point[:2] - SITE.xy)
                geom.set("quat", _quat(angle))
            geom.set("pos", _vector(point))
            world.append(geom)
        x, y = SITE.xy
        target = SITE.z + HOLD_HEIGHT + recipe.height / 2
        for side, dx in (("left", -.087), ("right", .087)):
            _camera(world, f"entry_held_{side}", (x + dx, y + .145, target + .029),
                    (x, y, target), 26)
        return ET.tostring(root, encoding="unicode")


class GearTrial(StereoTrial):
    def __init__(self, cell, event, snapshot, order):
        super().__init__(cell, event, snapshot)
        if order not in DOG_RADIUS:
            raise ValueError("unknown gear order")
        self.order = replace(RECIPES[order], fixture="B")

    def observe(self, zone, expected=None):
        pose = super().observe(zone, expected or self.order)
        if zone in ("C", "B"):
            if pose.face != "front" or pose.tooth_phase_rad is None:
                raise Uncertain(f"{zone}: no visible tooth phase")
            self.event("phase", zone=zone, degrees=math.degrees(pose.tooth_phase_rad))
            if zone == "C":
                self.on_table = pose
            else:
                limit = self.order.bore * math.cos(math.pi / SEGMENTS) - self.order.shaft
                if not aligned(pose, PHASE_LIMIT_DEG) or math.dist(pose.xyz[:2], SITE.xy) >= limit:
                    raise Uncertain("B: optical phase or center out of tolerance")
                holes = [(c, h) for c, h in _contours(self.vision.views["B"])
                         if h is not None and len(c) >= 5]
                if len(holes) != 1:
                    raise Uncertain("ambiguous bore")
                _, _, _, center, size = _classify(*holes[0], self.cell.calibration("B"), SITE.z)
                _spindle(self.vision.views["B"], center, size)
        return pose

    def held(self, view):
        poses = []
        for _ in range(3):
            yield from self.b.settle(.025, view + "_sample")
            p = self.vision.held(view, self.b.arm.tcp, self.order)
            self.event("held", view=view, xyz=list(p.xyz), quality=p.quality)
            poses.append(p)
        if not consistent(poses):
            raise Uncertain("inconsistent held views")
        return poses[-1]

    def mount(self):
        yield from self.b.move([*SITE.xy, TRAVEL_Z], stage="gear_transfer")
        pose = yield from self.held("B")
        offset = offset_in_tool(self.b.arm, pose)
        released = yield from insert(
            self.b, self.order, offset, lambda: self.held("entry"), self.event,
            entry_clearance=.009, guard_factory=lambda m, emit: LocatorGuard(m, emit, "B"))
        if not released:
            if not self.b.arm.gripping():
                raise MotionFault("gear lost on retreat")
            self.event("retained")
            return
        self.snapshot("parked")
        yield from self.b.settle(.3, "stabilize")

    def assemble(self):
        self.execute("B")
        # The last C image precedes the top grasp. Always re-image after placing.
        for _ in range(2):
            if aligned(self.on_table, INDEX_LIMIT):
                break
            self.event("index", correction_deg=-math.degrees(self.on_table.tooth_phase_rad))
            self.run(self.b.place(STATIONS["C"], self.order, "C", index_rotation(self.on_table)))
            pose = self.observe("C", self.order)
            self.run(self.b.pick(pose.xyz, self.order, "C"))
        if not aligned(self.on_table, INDEX_LIMIT):
            raise Uncertain("C: phase correction limit")
        self.dwell("indexed", self.b.arm)
        self.run(self.mount())
        if self.b.watch is not None:
            return "BLOCKED"
        self.observe("B", self.order)
        self.snapshot("seated")
        return "SEATED"


def score_gear(cell, recipe):
    """Independent actual pose, engagement and clearance. No feedback into GearTrial."""
    d, model = cell.data, cell.model
    part = cell.parts[0]
    shaft = d.geom_xpos[model.geom("shaft_B").id]
    center = d.xpos[part]
    rot = d.xmat[part].reshape(3, 3)
    yaw = math.atan2(rot[1, 0], rot[0, 0])
    tilt = math.degrees(math.acos(np.clip(rot[2, 2], -1., 1.)))
    radial = math.dist(center[:2], shaft[:2])
    depth = shaft[2] + SHAFT_HEIGHT / 2 - center[2] + recipe.height / 2
    clearance = recipe.bore * math.cos(math.pi / SEGMENTS) - recipe.shaft
    errors, overlaps = [], []
    for i in range(2):
        pin = model.geom(f"pin_B_{i}").id
        x, y, _ = d.geom_xpos[pin] - shaft
        datum = math.atan2(y, x) - math.pi / 2
        errors.append(abs(math.degrees(math.remainder(yaw - datum, math.tau / recipe.teeth))))
        bottom = center[2] + recipe.bands[1][0] - DOG_HEIGHT
        overlaps.append(float(d.geom_xpos[pin, 2] + model.geom_size[pin, 2] - bottom))
    arm = cell.arms["R2"]
    free = arm.aperture > .033 and not arm.gripping() and not any(
        (x in cell.part_geoms and cell.robot_index[y]) or
        (y in cell.part_geoms and cell.robot_index[x]) for x, y in d.contact.geom)
    supported = cell.supported("B", part)
    still = bool(np.linalg.norm(d.cvel[part]) < .025)
    fits = (free and supported and still and tilt < 4 and radial < clearance
            and .005 < depth < .007 and max(errors) <= PHASE_LIMIT_DEG
            and all(.001 < h < DOG_HEIGHT for h in overlaps))
    return dict(assembled=bool(fits), released=bool(free), supported=bool(supported),
                retained=arm.gripping(), still=still, phase_deg=max(errors),
                engagement_mm=1000 * min(overlaps), radial_mm=radial * 1000,
                depth_mm=depth * 1000, tilt_deg=tilt)
