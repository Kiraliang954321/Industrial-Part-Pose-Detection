"""Opt-in disturbances at the sensor, classification or actuator boundary."""

from dataclasses import replace

from .perception import Vision


class FaultVision(Vision):
    def __init__(self, capture, calibration, fault):
        self.fault = fault
        super().__init__(capture, calibration)

    def _image(self, view):
        image = super()._image(view)
        if self.fault == f"black-{view}":
            image[:] = 0
        if self.fault == "occluded" and view == "I_side":
            width = image.shape[1]
            image[:, int(.39 * width):int(.62 * width)] = [182, 160, 100]
        return image

    def inspect(self, zone, alternate=False):
        pose = super().inspect(zone, alternate)
        if zone == "I" and self.fault == "wrong-recipe":
            # Corrupt a classifier output only. The saved optical inputs remain auditable.
            return replace(pose, recipe="gear" if pose.recipe == "bearing" else "bearing",
                           tooth_phase_rad=None)
        return pose


class Disturbance:
    """Single-shot mechanical test. Never supplies poses or a target to a controller."""

    def __init__(self, fault, cell, emit):
        self.fault, self.cell, self.emit = fault, cell, emit
        self.started = None
        self.body = None

    def __call__(self, segments):
        data = self.cell.data
        arm = self.cell.arms["R3" if self.fault == "slip" else "R1"]
        if self.fault == "empty" and any(s.name == "A_close" for s in segments):
            if self.started is None:
                self.started = data.time
                self.emit("injection", fault=self.fault, arm="R1")
            data.ctrl[arm.gripper_actuator] = .04
        if self.fault in ("drop", "slip"):
            drop = self.fault == "drop"
            force, duration = (-15., .012) if drop else (-11., .005)
            in_zone = any(s.name == ("A_lift" if drop else "B_exit") for s in segments)
            if self.started is None and in_zone and arm.tcp[2] > .855:
                for a, b in data.contact.geom:
                    other = b if a in arm.pads else a if b in arm.pads else None
                    if other in self.cell.part_geoms:
                        self.body = self.cell.model.geom_bodyid[other]
                        self.started = data.time
                        self.emit("injection", fault=self.fault, arm=arm.name, force_n=force,
                                  duration_s=duration)
                        break
            if self.body is not None:
                active = data.time - self.started < duration - 1e-8
                data.xfrc_applied[self.body, 1] = force if active else 0.
