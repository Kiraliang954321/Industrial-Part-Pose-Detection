"""R3 cartridge press and helical engagement with passive axial travel."""

import math
import xml.etree.ElementTree as ET

import numpy as np

from ..motion import MotionFault
from ..scene import _vector
from ..v2.assembly import insert
from ..v2.recipes import BEARING, SEGMENTS, SHAFT_HEIGHT
from .assembly import _quat
from .assembly_force import ForceMotion

PITCH = .002
TURNS = 2.5
CONTACT = {"friction": ".12 .00001 .00001", "condim": "3", "solref": ".002 1",
           "solimp": ".98 .995 .00005", "priority": "1", "material": "spindle"}


def tooling(root, process, clearance_um):
    world = root.find("worldbody")
    shaft = world.find("geom[@name='shaft_D1']")
    origin = np.fromstring(shaft.get("pos"), sep=" ")
    origin[2] -= SHAFT_HEIGHT / 2
    if process == "precision":
        _precision(root, world, origin, shaft, clearance_um)
    elif process == "press":
        _press(root, world, origin)
    else:
        _screw(root, world, origin, shaft)


def _precision(root, world, origin, shaft, clearance_um):
    """Tapered entry on a spring-centred XY floating arbor, with hard travel limits."""
    radius = BEARING.bore * math.cos(math.pi / SEGMENTS) - clearance_um * 1e-6
    carrier = ET.SubElement(world, "body", name="floating_arbor", pos=_vector(origin))
    for name, axis in (("dx", "1 0 0"), ("dy", "0 1 0")):
        ET.SubElement(carrier, "joint", type="slide", name=name, axis=axis, range="-.0006 .0006",
                      stiffness="120", damping="2", armature=".01")
    world.remove(shaft)
    shaft.set("pos", f"0 0 {SHAFT_HEIGHT / 2}")
    shaft.set("size", f"{radius} .00175")
    shaft.attrib.update(CONTACT)
    carrier.append(shaft)
    ET.SubElement(carrier, "geom", type="cylinder", size=f"{radius} .00075",
                  pos="0 0 .00075", **CONTACT)
    vertices = [[r*math.cos(t), r*math.sin(t), z]
                for r, z in ((radius, .005), (.00365, SHAFT_HEIGHT))
                for t in np.linspace(0, math.tau, 64, endpoint=False)]
    ET.SubElement(root.find("asset"), "mesh", name="lead_in", vertex=_vector(np.ravel(vertices)))
    ET.SubElement(carrier, "geom", type="mesh", mesh="lead_in", **CONTACT)


def _press(root, world, origin):
    # A four-leaf elastic interference mandrel. Its radial stroke is passive.
    for i in range(4):
        name = f"leaf_{i}"
        leaf = ET.SubElement(world, "body", name=name, pos=_vector(origin), quat=_quat(i*math.pi/2))
        ET.SubElement(leaf, "joint", name=name, type="slide", axis="-1 0 0",
                      stiffness="380", damping="1.2", armature=".001", range="0 .00075")
        points = [[x, y, z] for z, outer in ((.0002, .00453), (.004, .00453), (.0064, .00385))
                  for x in (.0031, outer) for y in (-.00045, .00045)]
        ET.SubElement(root.find("asset"), "mesh", name=name, vertex=_vector(np.ravel(points)))
        ET.SubElement(leaf, "geom", type="mesh", name=name, mesh=name, mass=".002", **CONTACT)
        ET.SubElement(root.find("sensor"), "jointpos", name=name, joint=name)


def _screw(root, world, origin, shaft):
    # Single-start external square thread. The four interrupted internal
    # lands are on the cartridge, separated by half-turns along the helix.
    spindle = ET.SubElement(world, "body", name="screw", pos=_vector(origin), gravcomp="1")
    ET.SubElement(spindle, "joint", type="slide", name="advance", axis="0 0 1",
                  range="0 .0068", stiffness="25", damping=".55", armature=".002")
    ET.SubElement(spindle, "joint", type="hinge", name="turn", axis="0 0 1",
                  armature=".000002", damping=".000015")
    world.remove(shaft)
    shaft.set("pos", f"0 0 {SHAFT_HEIGHT/2}")
    shaft.set("size", f".0031 {SHAFT_HEIGHT/2}")
    spindle.append(shaft)
    steps = 40
    half = math.atan(PITCH / (math.tau * .00355)) / 2
    for i in range(steps * 3):
        angle = i * math.tau / steps
        c, s = math.cos(angle / 2), math.sin(angle / 2)
        incline = _vector([c*math.cos(half), c*math.sin(half), s*math.sin(half), s*math.cos(half)])
        z = .00025 + i * PITCH / steps
        ET.SubElement(spindle, "geom", name=f"flight_{i}", type="box",
                      pos=_vector([.00355*math.cos(angle), .00355*math.sin(angle), z]),
                      quat=incline, size=".00060 .00034 .00022", mass=".00001", **CONTACT)
    cartridge = world.find("body[@name='stock_0']")
    for i in range(4):
        ET.SubElement(cartridge, "geom", name=f"land_{i}", type="box",
                      pos=_vector([(-1)**i*.0041, 0., .0011+i*PITCH/2]),
                      size=".00053 .00065 .00023", mass="0", **CONTACT)
    ET.SubElement(root.find("actuator"), "position", name="spindle", joint="turn",
                  kp=".015", kv=".00021", forcerange="-.004 .004", forcelimited="true")
    ET.SubElement(root.find("actuator"), "motor", name="preload", joint="advance",
                  ctrlrange="-.04 .04", ctrllimited="true")
    for key in ("turn", "advance"):
        ET.SubElement(root.find("sensor"), "jointpos", name=key, joint=key)


def _drive(motion, emit, reverse):
    arm = motion.arm
    data = arm.data
    motor = arm.model.actuator("spindle").id
    preload = arm.model.actuator("preload").id
    start = float(data.time)
    next_sample = start
    data.ctrl[preload] = -.015 if reverse else .035

    def check():
        nonlocal next_sample
        motion.watch()
        t = min(1., (data.time - start) / 4.)
        progress = .5 - .5 * math.cos(math.pi * t)
        command = math.tau * TURNS * (1.-progress if reverse else progress)
        data.ctrl[motor] = command
        angle = float(data.sensor("turn").data[0])
        z = float(data.sensor("advance").data[0])
        if not np.isfinite([angle, z]).all() or abs(command-angle) > .16 or z > .0067:
            raise MotionFault(f"D1: spindle lag {command-angle:.4f} rad, advance {z*1000:.3f} mm")
        if data.time >= next_sample:
            emit("thread_sample", reverse=reverse, angle_rad=angle, advance_mm=z*1000)
            next_sample = data.time + .02

    yield from motion.settle(4.5, "D1_unscrew" if reverse else "D1_thread", guard=check)
    z = float(data.sensor("advance").data[0])
    emit("thread_end", reverse=reverse, advance_mm=z*1000)
    if (reverse and z > .00035) or (not reverse and not .0039 < z < .0067):
        raise MotionFault("D1: screw lead or return inconsistent")


class CartridgeMotion(ForceMotion):
    def move(self, point, **kwargs):
        yield from super().move(point, **kwargs)
        if kwargs["stage"] != "D1_insert" or kwargs["guard"].blocked:
            return
        if self.motion.cell.process == "thread":
            yield from _drive(self.motion, self.emit, False)
            yield from _drive(self.motion, self.emit, True)
        elif self.motion.cell.process == "press":
            compression = [float(self.arm.data.sensor(f"leaf_{i}").data[0]) for i in range(4)]
            self.emit("pressed", compression_um=[v*1e6 for v in compression])
            if sum(compression) < .00010 or max(compression) > .00065:
                raise MotionFault("D1: interference not confirmed")


class JoinMixin:
    def _insert(self, motion, recipe, offset, recheck, emit):
        if self.cell.process in ("press", "thread", "precision"):
            return (yield from insert(CartridgeMotion(motion, emit), recipe, offset, recheck,
                                      emit, entry_clearance=.009))
        return (yield from super()._insert(motion, recipe, offset, recheck, emit))


class JoinScore:
    def observe(self, event):
        super().observe(event)
        name = event["job"]
        body = self.actual.get(name)
        if body is None or event["event"] not in ("pressed", "thread_sample", "thread_end"):
            return
        record = self.records[name]
        cell = self.cell
        process = cell.process
        metrics = record.setdefault(process, {"loaded_samples": 0, "peak_n": 0.})
        prefix = "flight_" if process == "thread" else "leaf_"
        for i, (a, b) in enumerate(cell.data.contact.geom):
            if cell.model.geom_bodyid[a] == body:
                a, b = b, a
            if cell.model.geom_bodyid[b] == body and cell.model.geom(a).name.startswith(prefix):
                wrench = np.empty(6)
                cell.mj.mj_contactForce(cell.model, cell.data, i, wrench)
                metrics["peak_n"] = max(metrics["peak_n"], float(wrench[0]))
                if wrench[0] > .001:
                    metrics["loaded_samples"] += 1
                    break
        if process == "press":
            metrics["compression_um"] = event["compression_um"]
            metrics["passed"] = metrics["loaded_samples"] > 0
        elif event["event"] == "thread_sample" and not event["reverse"]:
            turns = event["angle_rad"] / math.tau
            if turns >= 1.5:
                metrics.setdefault("travel", []).append((turns, event["advance_mm"]))
        elif event["event"] == "thread_end":
            if not event["reverse"]:
                samples = metrics.pop("travel", [])
                metrics["lead_mm"] = (float(np.polyfit(*zip(*samples), 1)[0])
                                      if len(samples) > 5 else 0.)
                metrics["depth_mm"] = event["advance_mm"]
            else:
                metrics["return_mm"] = event["advance_mm"]
                metrics["passed"] = (metrics["loaded_samples"] > 10
                                     and abs(metrics["depth_mm"] - TURNS*PITCH*1000) < 1.6
                                     and 1.9 < metrics["lead_mm"] < 2.1
                                     and abs(event["advance_mm"]) < .35)

    def _assembly(self, record, body, zone):
        super()._assembly(record, body, zone)
        if self.cell.process == "precision":
            xy = [float(self.cell.data.joint(n).qpos[0]) for n in ("dx", "dy")]
            record["float_mm"] = float(np.linalg.norm(xy)*1000)
            record["assembled"] &= record.get("force_seat", {}).get("passed", False)
        if self.cell.process in ("thread", "press"):
            record["assembled"] &= (record.get(self.cell.process, {}).get("passed", False)
                                    and record.get("force_seat", {}).get("passed", False))
