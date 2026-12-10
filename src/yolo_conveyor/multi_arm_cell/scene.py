"""One MuJoCo model/data for all three arms, fixed cameras and colliding fixtures."""

import math
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

import cv2
import mujoco
import numpy as np

from yolo_conveyor.annular.assets import PARTS, annulus
from yolo_conveyor.simulation.panda_scene import panda_xml
from yolo_conveyor.simulation.robot_assets import audit_panda

from .config import (
    BASE_X,
    BASE_Y,
    BORE_RADIUS,
    FLANGE_RADIUS,
    FLANGE_WIDTH,
    HEIGHT,
    LOAD_OFFSETS,
    MAJOR_VIEW_SIZE,
    RIM_RADIUS,
    SHAFT_HEIGHT,
    SHAFT_RADIUS,
    STATIONS,
    TABLE_Z,
)
from .robot import Robot


def _vector(values):
    return " ".join(map(str, values))


def _camera(world, name, eye, target, fovy):
    z = np.subtract(eye, target)
    z /= np.linalg.norm(z)
    up = [0, 1, 0] if abs(z[2]) > .95 else [0, 0, 1]
    x = np.cross(up, z)
    x /= np.linalg.norm(x)
    ET.SubElement(world, "camera", name=name, pos=_vector(eye), fovy=str(fovy),
                  xyaxes=_vector([*x, *np.cross(z, x)]))


def _attach_robots(root, world, base, templates):
    sections = {tag: ET.SubElement(root, tag) for tag in ("tendon", "equality", "actuator", "contact", "sensor")}
    for name, x in BASE_X.items():
        robot = deepcopy(base)
        robot.set("pos", _vector((x, BASE_Y, TABLE_Z)))
        robot.set("quat", _vector((math.sqrt(0.5), 0, 0, math.sqrt(0.5))))
        hand = robot.find(".//body[@name='hand']")
        hand.find("site").set("pos", "0 0 0.128")
        ET.SubElement(hand, "site", name="wrist", pos="0 0 0", size=".002", rgba="0 0 0 0")
        for finger in hand.findall("body"):
            pad = finger.find("geom[@name]")
            pad.set("pos", "0 0 0.0696")
            pad.set("size", ".004 .004 .002")
            ET.SubElement(finger, "geom", name=f"{finger.get('name')}_extension",
                          pos="0 .005 .0615", size=".004 .002 .009", type="box",
                          material="thin_pad", mass="0")
        nodes = [robot]
        for tag, section in sections.items():
            if tag == "sensor":
                continue
            for template in templates[tag]:
                item = deepcopy(template)
                section.append(item)
                nodes.append(item)
        for node in nodes:
            for item in node.iter():
                for attr in ("name", "joint", "joint1", "joint2", "tendon", "body1", "body2"):
                    if attr in item.attrib:
                        item.set(attr, f"{name}_{item.get(attr)}")
        world.append(robot)
        for sensor in ("force", "torque"):
            ET.SubElement(sections["sensor"], sensor, name=f"{name}_{sensor}", site=f"{name}_wrist")


def _build_xml(assets, count, size, shaft_offset):
    root = ET.fromstring(panda_xml(assets, size))
    root.set("model", "MAC-V1")
    world, assets_node = root.find("worldbody"), root.find("asset")
    base = world.find("body[@name='link0']")
    templates = {tag: root.find(tag) for tag in ("tendon", "equality", "actuator", "contact")}
    for element in templates.values():
        root.remove(element)
    world.clear()
    _attach_robots(root, world, base, templates)
    ET.SubElement(world, "geom", name="table", type="box", pos="0 -.04 .78",
                  size="1.30 .68 .02", material="surface", friction=".85 .01 .001")
    for i, x in enumerate((-.95, 0, .95)):
        ET.SubElement(world, "light", name=f"light_{i}", pos=f"{x} -.2 1.9",
                      dir="0 .15 -1", diffuse=".55 .55 .55", specular=".11 .11 .11",
                      castshadow="false")
    ET.SubElement(assets_node, "material", name="fixture", rgba=".30 .52 .61 1",
                  specular=".03", shininess=".05")
    ET.SubElement(assets_node, "material", name="part_metal", rgba=".21 .22 .23 1",
                  specular=".16", shininess=".16")
    ET.SubElement(assets_node, "material", name="spindle", rgba=".84 .49 .13 1",
                  specular=".08", shininess=".1")
    for zone in "ICBD":
        station = STATIONS[zone]
        height = station.z - TABLE_Z
        ET.SubElement(world, "geom", name=f"support_{zone}", type="cylinder",
                      pos=_vector([*station.xy, TABLE_Z + height / 2]),
                      size=f".008 {height / 2}", material="fixture", friction=".85 .005 .0001")
    d = STATIONS["D"]
    ET.SubElement(world, "geom", name="shaft", type="cylinder",
                  pos=_vector([d.xy[0] + shaft_offset, d.xy[1], d.z + SHAFT_HEIGHT / 2]),
                  size=f"{SHAFT_RADIUS} {SHAFT_HEIGHT / 2}", material="spindle",
                  friction=".35 .005 .0001")
    _camera(world, "overview", (2.05, -2.05, 2.60), (0.0, -.13, 0.98), 45)
    for zone in "AIBD":
        x, y = STATIONS[zone].xy
        z = STATIONS[zone].z
        _camera(world, zone, (x, y, z + (.34 if zone == "A" else .175)), (x, y, z),
                37 if zone == "A" else 26)
        _camera(world, f"{zone}_side", (x, y + .145, z + .045), (x, y, z + .006), 27)
    for name, zone, z in (("R3_held", "B", 1.075), ("D_held", "D", d.z + .021)):
        x, y = STATIONS[zone].xy
        for side, dx in (("left", -.087), ("right", .087)):
            _camera(world, f"{name}_{side}", (x + dx, y + .145, z + .029), (x, y, z), 23)
    for index in range(count):
        name = f"bearing_{index}"
        body = ET.SubElement(world, "body", name=name, pos=_vector((0, 0, TABLE_Z + .01)))
        ET.SubElement(body, "freejoint", name=f"{name}_free")
        mass = PARTS["bearing"]["mass"]
        # Reuse the historical convex-sector construction and scale. Each sector
        # leaves a true open bore and contacts the spindle as a solid mesh.
        annulus(assets_node, body, f"{name}_rim", BORE_RADIUS, RIM_RADIUS, RIM_RADIUS,
                -HEIGHT / 2, HEIGHT / 2 - FLANGE_WIDTH, segments=24, mass=mass * .78)
        annulus(assets_node, body, f"{name}_flange", BORE_RADIUS, FLANGE_RADIUS, FLANGE_RADIUS,
                HEIGHT / 2 - FLANGE_WIDTH, HEIGHT / 2, segments=24, mass=mass * .22)
    return ET.tostring(root, encoding="unicode")


class Cell:
    mj = mujoco

    def __init__(self, assets: str | Path, faces=("front",), size=MAJOR_VIEW_SIZE, shaft_offset=0.0):
        if len(faces) > len(LOAD_OFFSETS) or any(face not in {"front", "back", "side"} for face in faces):
            raise ValueError("expected up to three front/back/side bearings")
        self.size, self.faces = size, tuple(faces)
        self.asset_root = audit_panda(assets)
        self.xml = _build_xml(self.asset_root, len(faces), size, shaft_offset)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        self.arms = {name: Robot(self, name) for name in BASE_X}
        self.parts = tuple(self.model.body(f"bearing_{i}").id for i in range(len(faces)))
        self.free_joints = tuple(self.model.jnt_qposadr[self.model.body_jntadr[i]] for i in self.parts)
        self.part_geoms = set(np.flatnonzero(np.isin(self.model.geom_bodyid, self.parts)))
        self.by_body = {body: arm for arm in self.arms.values() for body in arm.bodies}
        self.table = self.model.geom("table").id
        self.support = {"A": self.table, **{
            zone: self.model.geom(f"support_{zone}").id for zone in "ICBD"
        }}
        self.renderer = None
        self.reset()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close_renderer()

    def open_renderer(self):
        if self.renderer is None:
            self.renderer = mujoco.Renderer(self.model, height=self.size, width=self.size)

    def close_renderer(self):
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None

    def reset(self, seed=0):
        mujoco.mj_resetData(self.model, self.data)
        for arm in self.arms.values():
            arm.reset()
        rng = np.random.default_rng(seed)
        for address, face, offset in zip(self.free_joints, self.faces, LOAD_OFFSETS):
            xy = np.add(STATIONS["A"].xy, offset) + rng.uniform(-.011, .011, 2)
            z = TABLE_Z + (.013 if face == "side" else HEIGHT / 2) + .0003
            yaw = rng.uniform(-math.pi, math.pi)
            spin = np.array([math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])
            flip = {"front": [1., 0, 0, 0], "back": [0., 1, 0, 0],
                    "side": [math.sqrt(.5), math.sqrt(.5), 0, 0]}[face]
            q = np.zeros(4)
            mujoco.mju_mulQuat(q, spin, np.array(flip))
            # Free joints are written only for episode initialization.
            self.data.qpos[address:address + 7] = [*xy, z, *q]
        mujoco.mj_forward(self.model, self.data)

    def capture(self, camera):
        self.open_renderer()
        options = mujoco.MjvOption()
        options.geomgroup[3] = 0  # Panda collision meshes are visible only in debug views.
        self.renderer.update_scene(self.data, camera=camera, scene_option=options)
        return cv2.cvtColor(self.renderer.render(), cv2.COLOR_RGB2BGR)

    def calibration(self, camera):
        i = self.model.camera(camera).id
        focal = .5 * self.size / math.tan(math.radians(self.model.cam_fovy[i]) / 2)
        extrinsic = np.eye(4)
        extrinsic[:3, :3] = self.data.cam_xmat[i].reshape(3, 3) @ np.diag([1, -1, -1])
        extrinsic[:3, 3] = self.data.cam_xpos[i]
        return {"K": np.array([[focal, 0, self.size / 2], [0, focal, self.size / 2], [0, 0, 1]]),
                "T_world_camera_cv": extrinsic}

    def clear_of(self, arm, zone):
        station = STATIONS[zone]
        for geom_id in arm.collision_geoms:
            position = self.data.geom_xpos[geom_id]
            r = self.model.geom_rbound[geom_id]
            if (np.linalg.norm(position[:2] - station.xy) < .073 + r
                    and station.z - .025 - r < position[2] < station.z + .12 + r):
                return False
        return True

    def supported(self, zone, part=None, xy=None):
        support = self.support[zone]
        wrench = np.zeros(6)
        for index, contact in enumerate(self.data.contact):
            a, b = int(contact.geom1), int(contact.geom2)
            other = b if a == support else a if b == support else -1
            if other not in self.part_geoms:
                continue
            if part is not None and self.model.geom_bodyid[other] != part:
                continue
            if xy is not None and np.linalg.norm(contact.pos[:2] - xy) > .019:
                continue
            mujoco.mj_contactForce(self.model, self.data, index, wrench)
            if wrench[0] > .0005:
                return True
        return False

    def collision(self, data=None):
        data = self.data if data is None else data
        for contact in data.contact:
            if contact.dist >= -0.00005:
                continue
            a, b = int(contact.geom1), int(contact.geom2)
            ba, bb = int(self.model.geom_bodyid[a]), int(self.model.geom_bodyid[b])
            arm_a, arm_b = self.by_body.get(ba), self.by_body.get(bb)
            if arm_a is None and arm_b is None:
                continue
            if arm_a is not None and arm_b is not None:
                if arm_a is arm_b and {ba, bb} <= arm_a.fingers and contact.dist >= -.0005:
                    continue
                reason = "arm_self" if arm_a is arm_b else "arm_to_arm"
            else:
                arm, arm_body, other = (arm_b, bb, a) if arm_a is None else (arm_a, ba, b)
                if (other == self.table and arm_body == arm.base
                        or other in self.part_geoms and arm_body in arm.fingers):
                    continue
                reason = "arm_environment"
            return f"{reason}:{self.model.body(ba).name}/{self.model.body(bb).name}"
        return None
