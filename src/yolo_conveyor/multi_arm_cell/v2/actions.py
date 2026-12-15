"""Resumable joint/width targets. Only the clock owner may apply a sample."""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from yolo_conveyor.simulation.panda_scene import HOME

from ..config import OPEN
from ..handling import SIDE, GripWatch
from ..motion import DOWN, Motion, MotionFault
from .recipes import STATIONS, TRAVEL_Z


@dataclass
class Segment:
    arm: object
    name: str
    targets: np.ndarray
    guard: object = None
    loaded: bool = False
    cursor: int = 0
    interrupted: bool = False

    def command(self):
        sample = self.targets[self.cursor]
        self.arm.data.ctrl[self.arm.arm_actuators] = sample[:7]
        self.arm.data.ctrl[self.arm.gripper_actuator] = sample[7]
        self.cursor += 1

    @property
    def done(self):
        return self.interrupted or self.cursor == len(self.targets)


def _smooth(phase):
    return phase ** 3 * (10 + phase * (-15 + 6 * phase))


def _feed(phase, ramp):
    """Constant guarded feed between equal linear acceleration ramps."""
    edge = np.minimum(phase, 1. - phase)
    distance = np.where(edge < ramp, .5 * edge ** 2 / ramp, edge - .5 * ramp)
    fraction = distance / (1. - ramp)
    return np.where(phase < .5, fraction, 1. - fraction)


class Actions(Motion):
    """Adapt MAC-V1's Panda IK and preflight to one segment at a time."""

    def __init__(self, arm):
        super().__init__(arm)
        self.dt = arm.model.opt.timestep
        self.watch = None

    def _path(self, solutions, stage, duration=None, settle=.40, opening=None, guard=None,
              ramp_s=None, min_duration=0.):
        arm = self.arm
        start = arm.joints
        waypoints = np.vstack([start, *solutions])
        width = float(arm.data.ctrl[arm.gripper_actuator])
        if opening is None:
            opening = width
        if duration is None:
            peak = np.max(abs(np.diff(waypoints, axis=0))) * len(solutions)
            duration = max(.26, 1.875 * peak / 1.55, min_duration)
        count = math.ceil(duration / self.dt)
        phase = np.minimum(1., np.arange(1, count + math.ceil(settle / self.dt) + 1) / count)
        progress = _smooth(phase) if ramp_s is None else _feed(phase, ramp_s / duration)
        u = progress * len(solutions)
        t = np.empty((len(phase), 8))
        for joint in range(7):
            t[:, joint] = np.interp(u, np.arange(len(waypoints)), waypoints[:, joint])
        t[:, 7] = width + (opening - width) * _smooth(np.minimum(2 * phase, 1.))
        if (not np.isfinite(t).all() or (t[:, :7] < arm.arm_ranges[:, 0]).any()
                or (t[:, :7] > arm.arm_ranges[:, 1]).any()
                or t[:, 7].min() < -.00001 or t[:, 7].max() > OPEN + .00001):
            raise MotionFault(f"{stage}: invalid controls")
        return Segment(arm, stage, t, guard or self.watch, self.watch is not None)

    def move(self, position, rotation=DOWN, *, stage, linear=False, tolerance=.0015,
             duration=None, opening=None, guard=None, feed_m_s=None, speed_limit=None):
        point = np.asarray(position, dtype=float)
        start = self.arm.tcp
        distance = np.linalg.norm(point - start)
        count = max(1, math.ceil(distance / .013)) if linear else 1
        ramp = None
        if feed_m_s is not None:
            count = max(2, math.ceil(distance / .001))
            ramp = .24
            duration = max(2 * ramp, distance / feed_m_s + ramp)
        waypoints = np.linspace(start, point, count + 1)[1:]
        try:
            solutions = self._plan(waypoints, rotation)
            self.preflight(solutions, self.arm.aperture)
            segment = self._path(solutions, stage, duration=duration, opening=opening,
                                 guard=guard, ramp_s=ramp,
                                 min_duration=1.875 * distance / speed_limit if speed_limit else 0.)
            yield segment
            if segment.interrupted:
                return
        except MotionFault as exc:
            exc.add_note(f"{self.arm.name}: {stage}")
            raise
        error = np.linalg.norm(self.arm.tcp - point)
        if error > tolerance or np.linalg.norm(self.arm.rotation - rotation) > .035:
            raise MotionFault(f"{stage}: TCP error {1000 * error:.2f} mm")

    def settle(self, seconds, stage, guard=None):
        q = self.arm.data.ctrl[self.arm.arm_actuators]
        yield self._path([q], stage, duration=seconds, settle=0., guard=guard)

    def grip(self, opening, *, stage):
        yield self._path([self.arm.joints], stage, duration=.5, settle=0., opening=opening)

    def park(self):
        self.preflight([HOME], self.arm.aperture)
        yield self._path([HOME], "park", opening=OPEN)
        if np.max(abs(self.arm.joints - HOME)) > .016:
            raise MotionFault("park target error")

    def pick(self, xyz, recipe, zone, rotation=DOWN):
        point = np.array(xyz)
        approach = point - .043 * rotation[:, 2]
        yield from self.move([*approach[:2], TRAVEL_Z], rotation, stage=f"{zone}_approach",
                             opening=recipe.opening)
        yield from self.move(approach, rotation, stage=f"{zone}_pregrasp", linear=True)
        yield from self.move(point, rotation, stage=f"{zone}_grasp", linear=True, tolerance=.001)
        yield from self.grip(recipe.clamp, stage=f"{zone}_close")
        if not self.arm.gripping():
            raise MotionFault(f"{zone}: empty or asymmetric grasp at {self.arm.aperture * 2000:.1f} mm")
        self.watch = GripWatch(self.arm)
        yield from self.move([*point[:2], TRAVEL_Z], rotation, stage=f"{zone}_lift", linear=True)
        if not self.arm.gripping():
            raise MotionFault(f"{zone}: lifted grasp unconfirmed")

    def release(self, recipe, zone):
        if self.watch is None or not self.arm.gripping():
            raise MotionFault(f"{zone}: lost part before release")
        self.watch = None
        yield from self.grip(recipe.opening, stage=f"{zone}_release")
        if self.arm.gripping() or self.arm.aperture < recipe.opening - .001:
            raise MotionFault(f"{zone}: jaws did not open")

    def place(self, station, recipe, zone, rotation=DOWN, *, height=None, shift=None):
        z = station.z + (height if height is not None else recipe.height / 2) + .00055
        point = np.array([*station.xy, z])
        if shift is not None:
            point -= shift
        above = np.array([*point[:2], TRAVEL_Z])
        if np.linalg.norm(self.arm.tcp - above) > .002 or np.linalg.norm(self.arm.rotation - rotation) > .01:
            # Bound the long, loaded tray-to-platen transfer, particularly for
            # edge grasps and the heavier gear. Approach and park stay independent.
            yield from self.move(above, rotation, stage=f"{zone}_transfer",
                                 speed_limit=.32 if zone == "I" else None)
        yield from self.move(point, rotation, stage=f"{zone}_lower", linear=True)
        yield from self.release(recipe, zone)
        yield from self.move(above, rotation, stage=f"{zone}_withdraw", linear=True)
        yield from self.park()

    def flip(self):
        """Turn a side-gripped part over around the horizontal approach axis."""
        center = np.array([*STATIONS["C"].xy, TRAVEL_Z])
        for sign in (1, -1):
            joints = self.arm.joints
            path = []
            try:
                for angle in np.linspace(0, sign * math.pi, 13)[1:]:
                    rotation = cv2.Rodrigues(SIDE[:, 2] * angle)[0] @ SIDE
                    joints = self.controller.inverse_kinematics(center, rotation, joints)
                    path.append(joints)
                self.preflight(path, self.arm.aperture)
            except ValueError:
                continue
            yield self._path(path, "C_turn_over")
            return
        raise MotionFault("C: no clear turnover path")
