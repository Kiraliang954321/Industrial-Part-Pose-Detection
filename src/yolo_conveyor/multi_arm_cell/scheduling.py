"""Limited parallel operation of two arms with disjoint swept volumes."""

import numpy as np

from .motion import DOWN, MotionFault


class LoadingApproach:
    """R1 approaches its next observation pose while R3 works on the spindle."""

    def __init__(self, feeder, assembler, now):
        self.feeder, self.assembler = feeder, assembler
        self.start = now
        self.from_q = feeder.arm.joints
        if feeder.arm.aperture < .033:
            raise MotionFault("lookahead requires unloaded open jaws")
        self.to_q = feeder._plan([[-1.04, -.14, 1.115]], DOWN)[0]
        self.duration = max(.8, 1.875 * np.max(np.abs(self.to_q - self.from_q)) / .9)
        self.simultaneous = False
        feeder.region = self._left
        try:
            feeder.preflight([self.to_q], feeder.arm.aperture)
            self.right(assembler.arm.data)
        finally:
            feeder.region = None
        assembler.region = self.right

    def _left(self, data):
        if self.feeder.arm.x_extent(data)[1] >= -.29:
            raise MotionFault("R1 lookahead left its reserved swept volume")

    def right(self, data):
        # The R3 check includes the TCP radius of the bearing and its allowed
        # holding displacement as well as the robot collision geometry.
        arm = self.assembler.arm
        if min(arm.x_extent(data)[0], data.site_xpos[arm.tcp_id, 0] - .018) <= .12:
            raise MotionFault("R3 left the application swept volume")

    def advance(self, now):
        arm = self.feeder.arm
        self._left(arm.data)
        self.right(arm.data)
        s = min(1., (now - self.start) / self.duration)
        smooth = s ** 3 * (10. + s * (-15. + 6. * s))
        arm.data.ctrl[arm.arm_actuators] = self.from_q + smooth * (self.to_q - self.from_q)
        speeds = arm.data.qvel
        other = self.assembler.arm
        overlapping = np.max(np.abs(speeds[arm.arm_dofs])) > .015 and np.max(np.abs(speeds[other.arm_dofs])) > .015
        first_overlap = overlapping and not self.simultaneous
        self.simultaneous |= overlapping
        done = now - self.start > self.duration + .6
        if done:
            if np.max(np.abs(arm.joints - self.to_q)) > .008:
                raise MotionFault("R1 lookahead servo did not settle")
            self.assembler.region = None
        return first_overlap, done
