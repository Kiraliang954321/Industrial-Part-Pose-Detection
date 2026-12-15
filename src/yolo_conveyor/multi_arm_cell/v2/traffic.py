"""Preflight simultaneous motions without putting workpiece truth in the planner."""

from dataclasses import dataclass

import mujoco
import numpy as np

from yolo_conveyor.simulation.panda_scene import HOME

from ..motion import MotionFault


@dataclass(frozen=True)
class Sweep:
    low: np.ndarray
    high: np.ndarray

    def union(self, other):
        return Sweep(np.minimum(self.low, other.low), np.maximum(self.high, other.high))

    def conflicts(self, other, margin=.014):
        # Pair every swept link (including the gripped load) with the other
        # arm's links. This is conservative even if their phase timing changes.
        if (np.any(self.high.max(axis=0) + margin < other.low.min(axis=0))
                or np.any(other.high.max(axis=0) + margin < self.low.min(axis=0))):
            return False
        overlap = ((self.low[:, None] <= other.high + margin)
                   & (self.high[:, None] + margin >= other.low))
        return bool(overlap.all(axis=2).any())


def bounds(arm, data, loaded):
    ids = arm.collision_geoms
    local = arm.model.geom_aabb[ids]
    matrices = data.geom_xmat[ids].reshape(-1, 3, 3)
    center = data.geom_xpos[ids] + np.einsum("nij,nj->ni", matrices, local[:, :3])
    extent = np.einsum("nij,nj->ni", abs(matrices), local[:, 3:])
    if loaded:
        # Circumscribe the largest stock plus allowed offset, in every orientation.
        center = np.vstack((center, data.site_xpos[arm.tcp_id]))
        extent = np.vstack((extent, [.026] * 3))
    return Sweep(center - extent, center + extent)


class Traffic:
    """Combine future swept bounds at segment boundaries, sample live contacts each tick."""

    def __init__(self, cell):
        self.cell = cell
        self.scratch = mujoco.MjData(cell.model)
        self.committed = {}

    def plan(self, segment):
        arm = segment.arm
        d = self.scratch
        # A forward-kinematics scratchpad, never stepped, with only fixed
        # fixtures and robot encoders. Free bodies remain at compile defaults.
        for robot in self.cell.arms.values():
            d.qpos[robot.arm_qpos] = HOME
            d.qpos[robot.finger_qpos] = .04
        loaded = segment.loaded or segment.name.endswith(("_close", "_release"))
        sweep = bounds(arm, self.cell.data, loaded)
        stride = max(1, int(.016 / self.cell.model.opt.timestep))
        samples = list(range(0, len(segment.targets), stride))
        samples.append(len(segment.targets) - 1)
        for i in samples:
            sample = segment.targets[i]
            d.qpos[arm.arm_qpos] = sample[:7]
            d.qpos[arm.finger_qpos] = arm.aperture if loaded else sample[7]
            mujoco.mj_fwdPosition(arm.model, d)
            collision = self.cell.collision(d)
            if collision:
                raise MotionFault(f"{segment.name}: planned collision {collision}")
            sweep = sweep.union(bounds(arm, d, loaded))
        return sweep

    def blocker(self, arm, proposed):
        for name, other in self.cell.arms.items():
            if name == arm:
                continue
            occupied = self.committed.get(name)
            if occupied is None:
                occupied = bounds(other, self.cell.data, other.gripping())
            if proposed.conflicts(occupied):
                return name
        return None
