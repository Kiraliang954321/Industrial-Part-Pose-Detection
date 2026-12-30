"""Tooth-indexed dog couplings. Only the evaluator reads workpiece transforms."""

import math
import xml.etree.ElementTree as ET

import numpy as np

from yolo_conveyor.annular.assets import annulus

from ..scene import _vector
from ..v2.assembly import ContactGuard, insert
from ..v2.correction import aligned
from ..v2.recipes import RECIPES

DOG_RADIUS = {"gear": .01345, "gear_l": .01635}
DOG_HEIGHT = .0024
PIN_GAP = .0008
PHASE_LIMIT_DEG = 3.
CONTACT = {"solref": ".003 1", "solimp": ".95 .99 .0001", "friction": ".3 .005 .0001", "condim": "4"}


def _quat(angle):
    return _vector([math.cos(angle / 2), 0., 0., math.sin(angle / 2)])


def _pin_height(recipe):
    # Top of the pin clears the underside of the wide band when fully seated.
    return recipe.height / 2 + recipe.bands[1][0] - PIN_GAP


def _grip_band(asset, body, index, recipe):
    # The 24-sided V2 handling band can roll several degrees between loaded
    # fingers over the slow insert. Four sectors per tooth keep the collision
    # surface periodic with the crown and bound this polygon approximation.
    prefix = f"stock_{index}_1_"
    for geom in body.findall("geom"):
        if geom.get("name", "").startswith(prefix):
            asset.remove(asset.find(f"mesh[@name='{geom.get('mesh')}']"))
            body.remove(geom)
    low, high, lower, upper, fraction = recipe.bands[1]
    annulus(asset, body, f"stock_{index}_1", recipe.bore, lower, upper, low, high,
            segments=4 * recipe.teeth, material=f"alloy_{index}", mass=recipe.mass * fraction)


def add_locators(root, parts, *, wrong_phase=False, process="standard"):
    """Register one narrow underside dog per tooth with two opposing fixture pins.

    Both tooth counts are 4k+2, so ±Y bisects two dogs for the +X tooth datum.
    A half-pitch fault rotates the actual fixture, unknown to the controller.
    """
    world = root.find("worldbody")
    for index, part in enumerate(parts):
        if part.recipe not in DOG_RADIUS:
            continue
        recipe = RECIPES[part.recipe]
        body = world.find(f"body[@name='stock_{index}']")
        _grip_band(root.find("asset"), body, index, recipe)
        radius = DOG_RADIUS[part.recipe]
        z = recipe.bands[1][0] - DOG_HEIGHT / 2
        for i in range(recipe.teeth):
            angle = math.tau * i / recipe.teeth
            # The dogs are part of the catalog band mass, not added ballast.
            ET.SubElement(body, "geom", name=f"dog_{index}_{i}", type="box",
                          pos=_vector([radius * math.cos(angle), radius * math.sin(angle), z]),
                          size=_vector([.00075, .0004, DOG_HEIGHT / 2]), quat=_quat(angle),
                          material=f"alloy_{index}", mass="0", **CONTACT)
    for name, radius in DOG_RADIUS.items():
        recipe = RECIPES[name]
        zone = recipe.fixture
        shaft = world.find(f"geom[@name='shaft_{zone}']")
        x, y, middle = np.fromstring(shaft.get("pos"), sep=" ")
        z = middle - float(shaft.get("size").split()[1])
        height = _pin_height(recipe)
        angle = math.pi / recipe.teeth if wrong_phase else 0.
        ET.SubElement(world, "geom", name=f"rail_{zone}", type="box",
                      pos=_vector([x, y, z - .002]), size=_vector([.0015, radius + .001, .001]),
                      quat=_quat(angle), material="fixture")
        for i, sign in enumerate((-1, 1)):
            point = [x - sign * radius * math.sin(angle), y + sign * radius * math.cos(angle),
                     z + (height - .001) / 2]
            ET.SubElement(world, "geom", name=f"pin_{zone}_{i}", type="box",
                          pos=_vector(point), size=_vector([.00048, .00065, (height + .001) / 2]),
                          quat=_quat(angle), material="spindle", **CONTACT)
        if process == "mesh":
            from .mesh import add_transmission

            add_transmission(root, recipe, radius)
    if process == "force":
        from .assembly_force import precision_shaft

        precision_shaft(world)


class LocatorGuard(ContactGuard):
    """Simulated fixture contact switch combined with the standard wrist guard."""

    def __init__(self, motion, emit, zone):
        super().__init__(motion, emit)
        self.pins = tuple(self.arm.model.geom(f"pin_{zone}_{i}").id for i in range(2))

    def __call__(self):
        if super().__call__():
            return True
        for pin in self.pins:
            if pin in self.arm.data.contact.geom:
                self.blocked = True
                self.emit("locator_contact", pin=self.arm.model.geom(pin).name)
                return True
        return False


class AssemblyMixin:
    def _insert(self, motion, recipe, offset, recheck, emit):
        # V2 confirms the tooth phase at B before claiming its single-use ticket.
        # The held cameras recheck the face and offset, not the hidden tooth phase.
        def guard(arm_motion, log):
            if recipe.teeth:
                return LocatorGuard(arm_motion, log, recipe.fixture)
            return ContactGuard(arm_motion, log)

        # The tallest projection is the 6.5 mm shaft. At 0.6 mm nominal
        # release height this leaves 3.1 mm of air before the guarded feed.
        process = getattr(self.cell, "process", "standard")
        if process == "force" and not recipe.teeth:
            from .assembly_force import seat_with_feedback

            return (yield from seat_with_feedback(motion, recipe, offset, recheck, emit))
        released = yield from insert(motion, recipe, offset, recheck, emit, entry_clearance=.009,
                                     guard_factory=guard)
        if released and process == "mesh" and recipe.teeth:
            from .mesh import spin

            job = self.current["R3"]
            seen = yield from self.inspection.observe(motion, job, recipe.fixture)
            if not self._seated(recipe, seen.pose):
                from ..motion import MotionFault

                raise MotionFault("mesh: optical seating not confirmed before drive")
            yield from spin(motion, recipe, emit)
        return released

    def _seated(self, recipe, pose):
        return super()._seated(recipe, pose) and aligned(pose, PHASE_LIMIT_DEG)


class AssemblyEvaluatorMixin:
    """Score the actual dog/pin phase on release and again after visual inspection."""

    def observe(self, event):
        super().observe(event)
        job = event["job"]
        body = self.actual.get(job)
        if body is None:
            return
        record = self.records[job]
        if event["event"] in ("mesh_start", "mesh_sample", "mesh_end"):
            from .mesh import score_transmission

            score_transmission(self.cell, body, record, event, RECIPES[self.specs[body].recipe])
        if event["event"] == "force_seated":
            from .assembly_force import score_seat

            record["force_seat"] = score_seat(self.cell, body, event)

    def _assembly(self, record, body, zone):
        super()._assembly(record, body, zone)
        process = getattr(self.cell, "process", "standard")
        if process == "force":
            record["assembled"] &= record.get("force_seat", {}).get("passed", False)
        if process == "mesh" and "fit_at_release" in record:
            record["assembled"] &= record.get("transmission", {}).get("passed", False)
        recipe = RECIPES.get(self.specs[body].recipe)
        if not recipe or not recipe.teeth or zone != recipe.fixture:
            return
        cell = self.cell
        pin = cell.model.geom(f"pin_{zone}_1").id
        shaft = cell.model.geom(f"shaft_{zone}").id
        dx, dy, _ = cell.data.geom_xpos[pin] - cell.data.geom_xpos[shaft]
        datum = math.atan2(dy, dx) - math.pi / 2
        rotation = cell.data.xmat[body].reshape(3, 3)
        yaw = math.atan2(rotation[1, 0], rotation[0, 0])
        error = math.degrees(abs(math.remainder(yaw - datum, math.tau / recipe.teeth)))
        bottom = cell.data.xpos[body, 2] + recipe.bands[1][0] - DOG_HEIGHT
        engagement = cell.data.geom_xpos[pin, 2] + cell.model.geom_size[pin, 2] - bottom
        record.update(phase_error_deg=error, pin_engaged_mm=float(engagement * 1000),
                      assembled=bool(record["assembled"] and error <= PHASE_LIMIT_DEG
                                     and .001 < engagement < DOG_HEIGHT))
