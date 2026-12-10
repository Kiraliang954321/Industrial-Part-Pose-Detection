"""MuJoCo fixed-hold station derived from the project's screw proxy scene."""

import math
import xml.etree.ElementTree as ET

import mujoco

from yolo_conveyor.simulation.screw_scene import scene_xml
from .vision import IMAGE_SIZE


SETTLE_STEPS = 300


def station_xml() -> str:
    root = ET.fromstring(scene_xml(IMAGE_SIZE))
    world = root.find("worldbody")
    world.find("light").set("castshadow", "false")
    screw = world.find("body[@name='screw']")
    screw.remove(screw.find("freejoint"))
    ET.SubElement(screw, "joint", name="fixture_yaw", type="hinge", axis="0 0 1",
                  damping="0.0008", armature="0.00002")
    ET.SubElement(world, "geom", name="wrong_disk", type="cylinder", pos="1 1 0.03",
                  size="0.010 0.003", material="steel", contype="0", conaffinity="0")
    actuator = ET.SubElement(root, "actuator")
    ET.SubElement(actuator, "position", name="fixture_drive", joint="fixture_yaw", kp="0.035",
                  forcerange="-0.015 0.015")
    return ET.tostring(root, encoding="unicode")


class Station:
    def __init__(self):
        self.model = mujoco.MjModel.from_xml_string(station_xml())
        self.data = mujoco.MjData(self.model)
        self.screw_id = self.model.body("screw").id
        self.disk_id = self.model.geom("wrong_disk").id
        self.occluder_id = self.model.geom("occluder").id
        self.yaw_id = self.model.jnt_qposadr[self.model.joint("fixture_yaw").id]
        self.drive_id = self.model.actuator("fixture_drive").id
        self.model.geom_matid[self.occluder_id] = self.model.material("surface").id
        self.option = mujoco.MjvOption()
        self.option.sitegroup[:] = 0
        self.renderer = mujoco.Renderer(self.model, height=IMAGE_SIZE, width=IMAGE_SIZE)

    def close(self):
        self.renderer.close()

    def reset(self, kind: str, initial_deg: float | None, *, occluded: bool = False):
        if kind not in ("screw", "wrong_part", "empty") or (kind == "screw") != (initial_deg is not None):
            raise ValueError("invalid scenario")
        mujoco.mj_resetData(self.model, self.data)
        self.model.body_pos[self.screw_id] = (0, 0, 0.03) if kind == "screw" else (1, 1, 0.03)
        self.model.geom_pos[self.disk_id] = (0, 0, 0.03) if kind == "wrong_part" else (1, 1, 0.03)
        self.model.geom_pos[self.occluder_id] = (0, 0, 0.047) if occluded else (1, 1, 0.047)
        self.data.qpos[self.yaw_id] = math.radians(initial_deg or 0.0)
        self.data.ctrl[self.drive_id] = self.data.qpos[self.yaw_id]
        mujoco.mj_forward(self.model, self.data)

    def render(self):
        self.renderer.update_scene(self.data, camera="rgb", scene_option=self.option)
        return self.renderer.render().copy()

    def move(self, delta_deg: float):
        if not math.isfinite(delta_deg) or not 0 < abs(delta_deg) <= 45:
            raise ValueError("invalid relative actuator command")
        self.data.ctrl[self.drive_id] += math.radians(delta_deg)
        for _ in range(SETTLE_STEPS):
            mujoco.mj_step(self.model, self.data)

    def joint_deg_for_scoring(self) -> float:
        return math.degrees(float(self.data.qpos[self.yaw_id]))
