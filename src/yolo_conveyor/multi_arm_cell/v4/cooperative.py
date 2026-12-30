"""Two free bodies. R3 presents a shaft carrier to R2 after optical indexing."""

import math
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from yolo_conveyor.simulation.grasp_geometry import ray_to_plane

from ..handling import GripWatch, TURNED
from ..motion import MotionFault
from ..observation import Uncertain
from ..scene import _vector
from ..v2.actions import Actions
from ..v2.recipes import SEGMENTS, SHAFT_HEIGHT
from ..v3.assembly import DOG_HEIGHT, PHASE_LIMIT_DEG
from .gears import GearCell, GearTrial, SITE

# Known loading pose. Carrier frame origin is the seating plane.
LOAD = np.array([.47, .145, .890])
SEAT = np.array([*SITE.xy, SITE.z])
GRASP = np.array([0., 0., -.035])
HEIGHT = .064


class CooperativeCell(GearCell):
    def build_xml(self, parts, rng, shaft_offset):
        root = ET.fromstring(super().build_xml(parts, rng, shaft_offset))
        root.set("model", "MAC-V4-cooperative")
        world = root.find("worldbody")
        body = ET.SubElement(world, "body", name="carrier", pos=_vector(LOAD))
        ET.SubElement(body, "freejoint", name="carrier_free")
        # Explicit mass properties keep matched pin rotations dynamically comparable.
        ET.SubElement(body, "inertial", pos="0 0 -.032", mass=".045",
                      diaginertia=".000023 .000023 .000007")
        for name in ("support_B", "shaft_B", "rail_B", "pin_B_0", "pin_B_1"):
            geom = world.find(f"geom[@name='{name}']")
            world.remove(geom)
            geom.set("pos", _vector(np.fromstring(geom.get("pos"), sep=" ") - SEAT))
            if name == "support_B":
                geom.set("pos", "0 0 -.004")
                geom.set("size", ".023 .004")
            body.append(geom)
        ET.SubElement(body, "geom", name="handle", type="box", pos="0 0 -.032",
                      size=".012 .012 .024", material="fixture", condim="6",
                      friction="1 .005 .001", solref=".003 1", solimp=".95 .99 .0001")
        ET.SubElement(body, "geom", name="foot", type="box", pos="0 0 -.060",
                      size=".018 .018 .004", material="fixture")
        h = (LOAD[2] - HEIGHT - .8) / 2
        ET.SubElement(world, "geom", name="nest", type="box", material="fixture",
                      pos=_vector([*LOAD[:2], .8 + h]), size=_vector([.021, .021, h]))
        return ET.tostring(root, encoding="unicode")

    def _initialize(self, parts, rng):
        super()._initialize(parts, rng)
        self.carrier = self.model.body("carrier").id
        self.free_joints += (self.model.jnt_qposadr[self.model.joint("carrier_free").id],)
        self.handle = self.model.geom("handle").id
        self.part_geoms.add(self.handle)
        self.nest = self.model.geom("nest").id
        self.carrier_geoms = set(np.flatnonzero(self.model.geom_bodyid == self.carrier))

    def collision(self, data=None):
        reason = super().collision(data)
        if reason:
            return reason
        contacts = (self.data if data is None else data).contact
        for a, b in contacts.geom:
            if a in self.carrier_geoms or b in self.carrier_geoms:
                item, other = (a, b) if a in self.carrier_geoms else (b, a)
                if item == self.handle and other in self.arms["R3"].pads:
                    continue
                if other != self.nest and other not in self.part_geoms:
                    return "unexpected carrier contact"
        return None


def shaft_offset(image, camera, radius):
    """Find the copper shaft tip, excluding both smaller off-axis pins."""
    b, g, r = cv2.split(image.astype(np.int16))
    mask = ((r - g > 27) & (g - b > 22)).astype(np.uint8)
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    z = SITE.z + SHAFT_HEIGHT
    scale = camera["K"][0, 0] / (camera["T_world_camera_cv"][2, 3] - z)
    found = []
    for contour in contours:
        if len(contour) < 5:
            continue
        center, axes, _ = cv2.fitEllipse(contour)
        if max(abs(d / (2 * radius * scale) - 1) for d in axes) > .12:
            continue
        if cv2.contourArea(contour) < .8 * math.pi * (radius * scale) ** 2:
            continue
        found.append(ray_to_plane(np.add(center, .5), camera, z)[:2] - SEAT[:2])
    if len(found) != 1 or np.linalg.norm(found[0]) > .003:
        raise Uncertain("carrier: shaft absent, ambiguous or too far off center")
    return found[0]


class CooperativeTrial(GearTrial):
    def __init__(self, cell, event, snapshot, order):
        super().__init__(cell, event, snapshot, order)
        self.c = Actions(cell.arms["R3"])
        self.tare = None
        self.peak_n = self.peak_nm = 0.
        self.streak = self.longest = 0

    def monitor(self, segments):
        super().monitor(segments)
        if self.c.watch is not None and segments[0].arm is not self.c.arm:
            self.c.watch()
        if self.tare is not None:
            delta = self.c.arm.wrench - self.tare
            f, t = map(float, (np.linalg.norm(delta[:3]), np.linalg.norm(delta[3:])))
            self.peak_n, self.peak_nm = max(f, self.peak_n), max(t, self.peak_nm)
            # Same transient and sustained load criteria as V2 ContactGuard.
            self.streak = self.streak + 1 if f > 1.75 or t > .085 else 0
            self.longest = max(self.longest, self.streak)
            if not np.isfinite(delta).all() or f > 5 or self.streak >= 12:
                raise MotionFault("R3: presentation wrench limit")
            if not self.c.arm.gripping():
                raise MotionFault("R3: interrupted support grip")

    def measure(self):
        xy = shaft_offset(self.cell.capture("B"), self.cell.calibration("B"), self.order.shaft)
        self.event("shaft_rgb", offset_mm=(1000 * xy).tolist())
        return xy

    def present(self):
        c = self.c
        pickup = LOAD + GRASP
        target = SEAT + GRASP
        yield from c.move(pickup + [.065, 0, 0], TURNED, stage="carrier_ready", opening=.029)
        yield from c.move(pickup, TURNED, linear=True, stage="carrier_pick")
        yield from c.grip(.009, stage="carrier_close")
        if not c.arm.gripping():
            raise MotionFault("carrier: grasp not confirmed")
        c.watch = GripWatch(c.arm)
        yield from c.move(pickup + [0, 0, .010], TURNED, linear=True,
                          stage="carrier_lift", speed_limit=.04)
        if self.cell.nest in self.cell.data.contact.geom:
            raise MotionFault("carrier: still on nest")
        yield from c.move(target, TURNED, linear=True, stage="carrier_present", speed_limit=.10)
        xy = self.measure()
        if np.linalg.norm(xy) > .0002:
            yield from c.move(target - [*xy, 0.], TURNED, linear=True, stage="carrier_center")
        yield from c.settle(.12, "carrier_hold")
        if np.linalg.norm(self.measure()) > .00045 or not c.arm.gripping():
            raise Uncertain("carrier: centering or grasp unconfirmed")
        self.tare = c.arm.wrench.copy()
        self.snapshot("presented")

    def mount(self):
        yield from self.present()
        yield from super().mount()


def score_pair(cell, recipe):
    """Evaluate in the moving seat frame. No result is returned to the controller."""
    d, m = cell.data, cell.model
    gear, carrier = cell.parts[0], cell.carrier
    basis = d.xmat[carrier].reshape(3, 3)
    center = basis.T @ (d.xpos[gear] - d.xpos[carrier])
    rotation = basis.T @ d.xmat[gear].reshape(3, 3)
    tilt = math.degrees(math.acos(np.clip(rotation[2, 2], -1., 1.)))
    yaw = math.atan2(rotation[1, 0], rotation[0, 0])
    radial = math.hypot(*center[:2])
    depth = SHAFT_HEIGHT - center[2] + recipe.height / 2
    errors, overlaps = [], []
    for i in range(2):
        pin = m.geom(f"pin_B_{i}").id
        x, y, z = basis.T @ (d.geom_xpos[pin] - d.xpos[carrier])
        angle = math.atan2(y, x) - math.pi / 2
        errors.append(abs(math.degrees(math.remainder(yaw - angle, math.tau / recipe.teeth))))
        bottom = center[2] + recipe.bands[1][0] - DOG_HEIGHT
        overlaps.append(float(z + m.geom_size[pin, 2] - bottom))
    contacts = d.contact.geom
    clear = True
    suspended = True
    for a, b in contacts:
        for item, other in ((a, b), (b, a)):
            if m.geom_bodyid[item] == gear and cell.robot_index[other]:
                clear = False
            if m.geom_bodyid[item] == carrier and m.geom_bodyid[other] != gear:
                if item != cell.handle or other not in cell.arms["R3"].pads:
                    suspended = False
    arm = cell.arms["R2"]
    free = clear and arm.aperture > .033 and not arm.gripping()
    held = cell.arms["R3"].gripping() and suspended and cell.handle in contacts
    still = all(np.linalg.norm(d.cvel[k]) < .025 for k in (carrier, gear))
    supported = cell.supported("B", gear)
    fits = (held and free and still and supported and tilt < 4
            and radial < recipe.bore * math.cos(math.pi / SEGMENTS) - recipe.shaft
            and .005 < depth < .007 and max(errors) <= PHASE_LIMIT_DEG
            and all(.001 < h < DOG_HEIGHT for h in overlaps))
    return dict(assembled=bool(fits), released=bool(free), supported=bool(supported),
                retained=arm.gripping(), still=bool(still), phase_deg=max(errors),
                engagement_mm=1000 * min(overlaps), radial_mm=radial * 1000,
                depth_mm=depth * 1000, tilt_deg=tilt, carrier_held=bool(held),
                carrier_offset_mm=(1000 * (d.xpos[carrier] - SEAT)).tolist(),
                carrier_tilt_deg=math.degrees(math.acos(np.clip(basis[2, 2], -1., 1.))))
