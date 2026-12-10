"""Named Panda mappings and gripper encoder/contact feedback for a shared scene."""

import numpy as np

from yolo_conveyor.simulation.panda_scene import HOME

from .config import OPEN


class Robot:
    def __init__(self, cell, name):
        self.cell = cell
        self.name = name
        self.model, self.data, self.mj = cell.model, cell.data, cell.mj
        m = self.model
        joints = [m.joint(f"{name}_joint{i}").id for i in range(1, 8)]
        self.arm_qpos = m.jnt_qposadr[joints]
        self.arm_dofs = m.jnt_dofadr[joints]
        self.arm_ranges = m.jnt_range[joints]
        self.arm_actuators = np.array([m.actuator(f"{name}_actuator{i}").id for i in range(1, 8)])
        self.finger_qpos = np.array([
            m.jnt_qposadr[m.joint(f"{name}_finger_joint{i}").id] for i in (1, 2)
        ])
        self.gripper_actuator = m.actuator(f"{name}_actuator8").id
        self.tcp_id = m.site(f"{name}_grasp_tcp").id
        self.bodies = {i for i in range(1, m.nbody) if m.body(i).name.startswith(f"{name}_")}
        self.collision_geoms = np.flatnonzero(np.isin(m.geom_bodyid, tuple(self.bodies)) & (m.geom_contype != 0))
        self.base = m.body(f"{name}_link0").id
        self.fingers = {m.body(f"{name}_{side}_finger").id for side in ("left", "right")}
        self.pads = tuple(m.geom(f"{name}_{side}_finger_thin_pad").id for side in ("left", "right"))

    def reset(self):
        self.data.qpos[self.arm_qpos] = HOME
        self.data.qpos[self.finger_qpos] = OPEN
        self.data.ctrl[self.arm_actuators] = HOME
        self.data.ctrl[self.gripper_actuator] = OPEN

    @property
    def joints(self):
        return self.data.qpos[self.arm_qpos]

    @property
    def tcp(self):
        return self.data.site_xpos[self.tcp_id].copy()

    @property
    def rotation(self):
        return self.data.site_xmat[self.tcp_id].reshape(3, 3).copy()

    @property
    def aperture(self):
        return float(np.mean(self.data.qpos[self.finger_qpos]))

    @property
    def wrench(self):
        return np.concatenate([
            self.data.sensor(f"{self.name}_{sensor}").data for sensor in ("force", "torque")
        ])

    def gripping(self):
        # Two independently loaded pads must contact the same workpiece.
        # This is tactile feedback derived from the physics contacts, not a pose measurement.
        touched = [set(), set()]
        wrench = np.zeros(6)
        for index, contact in enumerate(self.data.contact):
            a, b = int(contact.geom1), int(contact.geom2)
            for channel, pad in enumerate(self.pads):
                other = b if a == pad else a if b == pad else -1
                if other in self.cell.part_geoms:
                    self.mj.mj_contactForce(self.model, self.data, index, wrench)
                    if wrench[0] > 0.06:
                        touched[channel].add(int(self.model.geom_bodyid[other]))
        return bool(touched[0] & touched[1]) and 0.0065 < self.aperture < 0.019

    def hold(self):
        self.data.ctrl[self.arm_actuators] = self.joints

    def x_extent(self, data):
        centers = data.geom_xpos[self.collision_geoms, 0]
        radii = self.model.geom_rbound[self.collision_geoms]
        return min(centers - radii), max(centers + radii)
