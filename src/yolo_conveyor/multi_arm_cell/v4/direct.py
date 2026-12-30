"""R2 mounts one bearing directly on a fixed pin at the former B buffer."""

from dataclasses import replace
import math
import xml.etree.ElementTree as ET

import numpy as np

from ..motion import DOWN, MotionFault
from ..observation import Uncertain
from ..scene import _camera, _vector
from ..v2.assembly import insert, offset_in_tool
from ..v2.inspection import consistent
from ..v2.perception import _classify, _contours, _spindle
from ..v2.recipes import BEARING, HOLD_HEIGHT, SEGMENTS, SHAFT_HEIGHT, STATIONS, TRAVEL_Z
from ..v3.scene import Cell
from .handover import Trial

PIN = replace(BEARING, fixture="B")
SITE = STATIONS["B"]


class PinCell(Cell):
    def build_xml(self, parts, rng, shaft_offset):
        if len(parts) != 1 or parts[0].recipe != PIN.name:
            raise ValueError("single bearing fixture")
        root = ET.fromstring(super().build_xml(parts, rng, 0.))
        root.set("model", "MAC-V4-direct")
        world = root.find("worldbody")
        x, y = SITE.xy
        ET.SubElement(world, "geom", name="shaft_B", type="cylinder",
                      pos=_vector((x + shaft_offset, y, SITE.z + SHAFT_HEIGHT / 2)),
                      size=f"{PIN.shaft} {SHAFT_HEIGHT / 2}", material="spindle",
                      friction=".35 .005 .0001")
        target = SITE.z + HOLD_HEIGHT + .008
        for side, dx in (("left", -.087), ("right", .087)):
            _camera(world, f"entry_held_{side}", (x + dx, y + .145, target + .029),
                    (x, y, target), 26)
        return ET.tostring(root, encoding="unicode")


class Direct(Trial):
    def observe(self, zone, expected=None):
        pose = super().observe(zone, expected or PIN)
        if zone == "B":
            if pose.face != "front" or math.dist(pose.xyz[:2], SITE.xy) > .0016:
                raise Uncertain("bearing off target or inverted")
            image = self.vision.views["B"]
            holes = [(c, h) for c, h in _contours(image) if h is not None and len(c) >= 5]
            if len(holes) != 1:
                raise Uncertain("ambiguous bore")
            _, _, _, center, size = _classify(*holes[0], self.cell.calibration("B"), SITE.z)
            _spindle(image, center, size)
        return pose

    def held(self, view):
        poses = []
        for _ in range(3):
            yield from self.b.settle(.025, view + "_sample")
            pose = self.vision.held(view, self.b.arm.tcp, PIN)
            self.event("held", view=view, xyz=list(pose.xyz), quality=pose.quality)
            poses.append(pose)
        if not consistent(poses):
            raise Uncertain("inconsistent stereo observations")
        return poses[-1]

    def mount(self):
        yield from self.b.move([*SITE.xy, TRAVEL_Z], DOWN, stage="pin_transfer")
        initial = yield from self.held("B")
        offset = offset_in_tool(self.b.arm, initial)
        released = yield from insert(self.b, PIN, offset, lambda: self.held("entry"),
                                     self.event, entry_clearance=.009)
        if not released:
            if not self.b.arm.gripping():
                raise MotionFault("part not retained after retreat")
            self.event("retained", tcp=self.b.arm.tcp.tolist())
            return
        self.snapshot("parked")
        yield from self.b.settle(.3, "stabilize")
        self.event("verify")

    def assemble(self, policy):
        self.execute(policy)
        self.run(self.mount())
        if self.b.watch is not None:
            return "BLOCKED"
        self.observe("B", PIN)
        self.snapshot("seated")
        return "SEATED"


def score_pin(cell):
    """Independent, post-action measurements. Never passed into motion control."""
    data = cell.data
    body = cell.parts[0]
    shaft = data.geom_xpos[cell.model.geom("shaft_B").id]
    center = data.xpos[body]
    radius = math.dist(center[:2], shaft[:2])
    depth = shaft[2] + SHAFT_HEIGHT / 2 - center[2] + PIN.height / 2
    tilt = math.degrees(math.acos(np.clip(data.xmat[body, 8], -1., 1.)))
    clearance = PIN.bore * math.cos(math.pi / SEGMENTS) - PIN.shaft
    supported = cell.supported("B", body)
    still = bool(np.linalg.norm(data.cvel[body]) < .025)
    arm = cell.arms["R2"]
    free = arm.aperture > .033 and not arm.gripping() and not any(
        (x in cell.part_geoms and cell.robot_index[y]) or
        (y in cell.part_geoms and cell.robot_index[x]) for x, y in data.contact.geom)
    return dict(radial_mm=1000 * radius, depth_mm=1000 * depth, tilt_deg=tilt,
                clearance_mm=1000 * clearance, released=bool(free), supported=bool(supported),
                still=still, retained=arm.gripping(),
                assembled=bool(free and supported and still and tilt < 4
                               and radius < clearance and .005 < depth < .007))
