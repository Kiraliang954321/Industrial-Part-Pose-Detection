"""Single physics owner for the three Panda controllers."""

import mujoco
import numpy as np

from ..motion import MotionFault


class Clock:
    def __init__(self, cell, event, tick=None):
        self.cell = cell
        self.event = event
        self.tick = tick
        self.before_step = None
        self.disturbance = None
        self.joints = np.concatenate([arm.arm_qpos for arm in cell.arms.values()])
        self.actuators = np.concatenate([arm.arm_actuators for arm in cell.arms.values()])
        self.ranges = np.concatenate([arm.arm_ranges for arm in cell.arms.values()])

    def step(self, segments):
        if self.before_step is not None:
            self.before_step()
        for segment in segments:
            segment.command()
        if self.disturbance:
            self.disturbance(segments)
        mujoco.mj_step(self.cell.model, self.cell.data)
        q = self.cell.data.qpos[self.joints]
        if (not np.isfinite(q).all() or (q < self.ranges[:, 0] - .005).any()
                or (q > self.ranges[:, 1] + .005).any()
                or np.max(abs(q - self.cell.data.ctrl[self.actuators])) > .25):
            raise MotionFault("joint limit, invalid feedback or excessive servo lag")
        collision = self.cell.collision()
        if collision:
            self.event("collision", arm=segments[0].arm.name, reason=collision)
            raise MotionFault(collision)
        for segment in segments:
            if segment.guard is not None and segment.guard():
                segment.arm.hold()
                segment.interrupted = True
        if self.tick is not None:
            self.tick(segments)

    def run(self, routine):
        for segment in routine:
            self.event("stage", arm=segment.arm.name, stage=segment.name, loaded=segment.loaded)
            while not segment.done:
                self.step([segment])
