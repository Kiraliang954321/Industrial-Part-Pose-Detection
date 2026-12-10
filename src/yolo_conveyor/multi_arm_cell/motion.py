"""Validated joint trajectories executed by the model's position actuators."""

import math

import numpy as np

from yolo_conveyor.simulation.grasp_geometry import downward_rotation
from yolo_conveyor.simulation.panda_control import PandaController, Stage
from yolo_conveyor.simulation.panda_scene import HOME

DOWN = downward_rotation(math.pi / 2)


class MotionFault(ValueError):
    pass


class Motion:
    def __init__(self, arm, tick=None):
        self.arm = arm
        self.cell = arm.cell
        self.controller = PandaController(arm)
        self.check = arm.mj.MjData(arm.model)
        self.tick = tick
        self.region = None

    def _plan(self, waypoints, rotation):
        seed = self.arm.joints
        solutions = []
        for point in waypoints:
            try:
                seed = self.controller.inverse_kinematics(point, rotation, seed)
            except ValueError as exc:
                raise MotionFault(str(exc)) from exc
            solutions.append(seed)
        return solutions

    def preflight(self, solutions, grip):
        arm, check = self.arm, self.check
        # Copy only actuator/encoder state. Scratch free bodies stay outside the
        # workcell. Live object contacts and grip feedback are monitored during execution.
        check.qpos[:] = arm.model.qpos0
        for index, address in enumerate(self.cell.free_joints):
            check.qpos[address:address + 3] = [4 + index, 0, 2]
        for neighbor in self.cell.arms.values():
            check.qpos[neighbor.arm_qpos] = neighbor.joints
            check.qpos[neighbor.finger_qpos] = neighbor.data.qpos[neighbor.finger_qpos]
        previous = arm.joints
        for goal in solutions:
            steps = max(2, math.ceil(np.max(np.abs(goal - previous)) / .045) + 1)
            for fraction in np.linspace(0, 1, steps):
                check.qpos[arm.arm_qpos] = previous + fraction * (goal - previous)
                check.qpos[arm.finger_qpos] = grip
                arm.mj.mj_forward(arm.model, check)
                if self.region is not None:
                    self.region(check)
                error = self.cell.collision(check)
                if error is not None:
                    raise MotionFault(f"trajectory collision: {error}")
            previous = goal

    def follow(self, solutions, stage, guard=None, settle=.46):
        arm = self.arm
        grip = float(arm.data.ctrl[arm.gripper_actuator])
        self.preflight(solutions, arm.aperture)
        previous = arm.joints
        stages = []
        for q in solutions:
            duration = max(.18, 1.875 * float(np.max(np.abs(q - previous))) / 1.25)
            stages.append(Stage(stage, q, grip, duration))
            previous = q
        stages.append(Stage("hold", previous, grip, settle))
        self._execute(stages, guard, stage)

    def _execute(self, stages, guard, stage_label=None):
        def observe(stage):
            if self.tick is not None:
                self.tick(self.arm.name, stage_label or stage)
            error = self.cell.collision()
            if error is not None:
                raise MotionFault(error)
            if guard is not None:
                guard()

        try:
            self.controller.execute(stages, observe)
        except BaseException:
            self.arm.hold()
            raise

    def move(self, position, rotation=None, *, stage, linear=False, guard=None, tolerance=.0015):
        if rotation is None:
            rotation = DOWN
        p = np.asarray(position, dtype=float)
        start = self.arm.tcp
        n = max(1, math.ceil(np.linalg.norm(p - start) / .018)) if linear else 1
        waypoints = [start + f * (p - start) for f in np.linspace(0, 1, n + 1)[1:]]
        try:
            solutions = self._plan(waypoints, rotation)
            self.follow(solutions, stage, guard)
        except MotionFault as exc:
            # Preserve the contact/stop type so callers can distinguish a guarded retreat.
            exc.add_note(f"{self.arm.name}: {stage}")
            raise
        error = np.linalg.norm(self.arm.tcp - p)
        if error > tolerance or np.linalg.norm(self.arm.rotation - rotation) > .035:
            raise MotionFault(f"{stage} servo target error: {1000 * error:.2f} mm")

    def grip(self, opening, *, stage):
        self._execute([Stage(stage, self.arm.joints, opening, .60)], None)

    def park(self, guard=None):
        self.follow([HOME], "park", guard)
        if np.max(np.abs(self.arm.joints - HOME)) > .016:
            raise MotionFault("park servo target error")

    def settle(self, seconds, stage, guard=None):
        arm = self.arm
        self._execute([Stage(stage, arm.joints, arm.data.ctrl[arm.gripper_actuator], seconds)], guard)
