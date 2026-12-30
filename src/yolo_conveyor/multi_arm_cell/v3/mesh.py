"""Driven arbor and passive 12-tooth spur pinion. No kinematic gear constraint."""

import math
import xml.etree.ElementTree as ET

import numpy as np

from ..config import TABLE_Z
from ..motion import MotionFault
from ..scene import _vector
from .assembly import CONTACT, _quat

FOLLOWER_TEETH = 12
TURN_S = 5.


def add_transmission(root, recipe, radius):
    """The underside lugs drive the pinion; the fork ends below the pinion."""
    world = root.find("worldbody")
    zone = recipe.fixture
    shaft = world.find(f"geom[@name='shaft_{zone}']")
    origin = np.fromstring(shaft.get("pos"), sep=" ")
    origin[2] -= float(shaft.get("size").split()[1])
    driver = ET.SubElement(world, "body", name=f"driver_{zone}", pos=_vector(origin))
    ET.SubElement(driver, "joint", type="hinge", name=f"input_{zone}", axis="0 0 1",
                  damping=".0002", armature=".00002")
    for label in (f"support_{zone}", f"shaft_{zone}", f"rail_{zone}", f"pin_{zone}_0", f"pin_{zone}_1"):
        geom = world.find(f"geom[@name='{label}']")
        world.remove(geom)
        local = np.fromstring(geom.get("pos"), sep=" ") - origin
        if label.startswith("pin_"):
            size = np.fromstring(geom.get("size"), sep=" ")
            size[2] -= .0002
            local[2] -= .0002
            geom.set("size", _vector(size))
        geom.set("pos", _vector(local))
        driver.append(geom)
    ET.SubElement(root.find("actuator"), "position", name=f"motor_{zone}", joint=f"input_{zone}",
                  kp=".08", kv=".002", forcerange="-.008 .008", forcelimited="true")
    for role in ("input", "output"):
        ET.SubElement(root.find("sensor"), "jointpos", name=f"{role}_encoder_{zone}",
                      joint=f"{role}_{zone}")
    pitch = radius * FOLLOWER_TEETH / recipe.teeth
    level = recipe.height / 2 + recipe.bands[1][0] - .00067
    x, y, z = origin + [0., radius + pitch, level]
    pedestal_half = (z - .00034 - TABLE_Z) / 2
    ET.SubElement(world, "geom", type="cylinder", pos=_vector([x, y, TABLE_Z + pedestal_half]),
                  size=f".003 {pedestal_half}", material="fixture")
    pinion = ET.SubElement(world, "body", name=f"pinion_{zone}", pos=_vector([x, y, z]))
    ET.SubElement(pinion, "joint", type="hinge", axis="0 0 1", name=f"output_{zone}",
                  damping=".000015", armature=".0000004")
    ET.SubElement(pinion, "geom", type="cylinder", size=f"{pitch - .0012} .00032",
                  material="spindle", mass=".005", **CONTACT)
    # Painted witness stripe for the viewer, separate from the collision teeth.
    ET.SubElement(pinion, "geom", type="box", pos=".0038 0 .00033", size=".0035 .0006 .00001",
                  rgba=".15 .67 .82 1", mass="0", contype="0", conaffinity="0")
    for i in range(FOLLOWER_TEETH):
        a = math.tau * i / FOLLOWER_TEETH - math.pi / 2
        ET.SubElement(pinion, "geom", name=f"spur_{zone}_{i}", type="box", quat=_quat(a),
                      pos=_vector([(pitch - .00025) * math.cos(a), (pitch - .00025) * math.sin(a), 0.]),
                      size=".0011 .00105 .00032", material="spindle", mass=".0001", **CONTACT)


def spin(motion, recipe, emit):
    """Command only the input servo. Read station encoders, never the stock pose."""
    arm = motion.arm
    data = arm.data
    zone = recipe.fixture
    motor = arm.model.actuator(f"motor_{zone}").id
    initial = float(data.ctrl[motor])
    start = float(data.time)
    next_sample = start

    def monitor():
        nonlocal next_sample
        now = float(data.time)
        t = min(1., (now - start) / TURN_S)
        command = initial + math.tau * t**3 * (10. + t * (6. * t - 15.))
        data.ctrl[motor] = command
        angle = float(data.sensor(f"input_encoder_{zone}").data[0])
        output = float(data.sensor(f"output_encoder_{zone}").data[0])
        if not np.isfinite([angle, output]).all() or abs(angle - command) > .12:
            raise MotionFault(f"{zone}: transmission jam or encoder error")
        if now >= next_sample:
            emit("mesh_sample", zone=zone, driver_rad=angle, follower_rad=output)
            next_sample = now + .01

    before = float(data.sensor(f"output_encoder_{zone}").data[0])
    emit("mesh_start", zone=zone)
    yield from motion.settle(TURN_S + .4, f"{zone}_drive", guard=monitor)
    delta = float(data.sensor(f"output_encoder_{zone}").data[0]) - before
    target = -math.tau * recipe.teeth / FOLLOWER_TEETH
    emit("mesh_end", zone=zone, follower_rad=delta, target_rad=target)
    if not abs(delta - target) < .05 * abs(target):
        raise MotionFault(f"{zone}: driven gear encoder ratio outside tolerance")


def score_transmission(cell, body, record, event, recipe):
    """Independent physical evidence, sampled at ~100 Hz during the drive test."""
    m, d = cell.model, cell.data
    zone = recipe.fixture
    rotation = d.xmat[body].reshape(3, 3)
    yaw = math.atan2(rotation[1, 0], rotation[0, 0])
    output = float(d.joint(f"output_{zone}").qpos[0])
    if event["event"] == "mesh_start":
        record["transmission"] = {"last_yaw": yaw, "input_rad": 0., "output_start_rad": output,
                                      "loaded_samples": 0, "samples": 0, "peak_tooth_n": 0.,
                                      "direct_drive_contact": False, "passed": False}
    stats = record["transmission"]
    stats["input_rad"] += math.remainder(yaw - stats["last_yaw"], math.tau)
    stats["last_yaw"] = yaw
    stats["samples"] += 1
    follower = m.body(f"pinion_{zone}").id
    driver = m.body(f"driver_{zone}").id
    load = 0.
    for index, (a, b) in enumerate(d.contact.geom):
        if m.geom_bodyid[a] == follower:
            a, b = b, a
        if m.geom_bodyid[b] != follower:
            continue
        if m.geom_bodyid[a] == driver:
            stats["direct_drive_contact"] = True
        if (m.geom_bodyid[a] == body and m.geom(a).name.startswith("dog_")
                and m.geom(b).name.startswith("spur_")):
            wrench = np.empty(6)
            cell.mj.mj_contactForce(m, d, index, wrench)
            load += float(wrench[0])
    stats["peak_tooth_n"] = max(stats["peak_tooth_n"], load)
    stats["loaded_samples"] += int(load > .0001)
    if event["event"] == "mesh_end":
        delta = output - stats.pop("output_start_rad")
        stats.pop("last_yaw")
        target = -recipe.teeth / FOLLOWER_TEETH
        actual = delta / stats["input_rad"] if abs(stats["input_rad"]) > .01 else 0.
        error = abs(actual / target - 1.)
        stats.update(output_rad=delta, measured_ratio=actual, target_ratio=target,
                     relative_error=error, passed=bool(
                         abs(stats["input_rad"] - math.tau) < .1 and error < .05
                         and stats["loaded_samples"] > 10 and not stats["direct_drive_contact"]))
