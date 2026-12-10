"""Contact-confirmed grasp, physical turnover and clearance assembly motions."""

import math

import cv2
import numpy as np

from .config import CLOSE, HEIGHT, OPEN, SHAFT_HEIGHT, STATIONS
from .motion import DOWN, MotionFault

SIDE = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])
TURNED = SIDE @ np.diag([-1., -1., 1.])
TRAVEL_Z = 1.075


class ContactStop(MotionFault):
    pass


class GripWatch:
    def __init__(self, arm):
        self.arm = arm
        self.next_check = 0.
        self.last_contact = float(arm.data.time)

    def __call__(self):
        now = float(self.arm.data.time)
        if now < self.next_check:
            return
        self.next_check = now + .012
        if self.arm.gripping():
            self.last_contact = now
        elif now - self.last_contact > .075:
            raise MotionFault(f"{self.arm.name}: loaded jaw contact lost")


def pick(motion, xyz, rotation=DOWN, *, zone):
    arm = motion.arm
    point = np.asarray(xyz, dtype=float)
    above = np.array([*point[:2], TRAVEL_Z])
    approach = point - .043 * rotation[:, 2]
    motion.move([*approach[:2], TRAVEL_Z], rotation, stage=f"{zone}_approach")
    motion.move(approach, rotation, stage=f"{zone}_pregrasp", linear=True)
    motion.move(point, rotation, stage=f"{zone}_grasp", linear=True, tolerance=.001)
    motion.grip(CLOSE, stage=f"{zone}_close")
    if not arm.gripping():
        raise MotionFault(f"{zone}: empty or asymmetric grasp at {arm.aperture * 2000:.2f} mm")
    watch = GripWatch(arm)
    motion.move(above, rotation, stage=f"{zone}_lift", linear=True, guard=watch)
    if not arm.gripping():
        raise MotionFault(f"{zone}: unconfirmed lifted part")
    return watch


def place(motion, station, rotation=DOWN, *, zone, guard, offset=None):
    arm = motion.arm
    shift = rotation @ offset if offset is not None else np.zeros(3)
    goal = np.array([*station.xy, station.z + HEIGHT / 2 + .00055]) - shift
    above = np.array([*goal[:2], TRAVEL_Z])
    if np.linalg.norm(arm.tcp - above) > .003:
        motion.move(above, rotation, stage=f"{zone}_transfer", guard=guard)
    motion.move(goal, rotation, stage=f"{zone}_lower", linear=True, guard=guard)
    motion.grip(OPEN, stage=f"{zone}_release")
    if arm.gripping() or arm.aperture < .033:
        raise MotionFault(f"{zone}: failed to open loaded jaws")
    away = goal + np.array([0., 0., .040])
    motion.move(away, rotation, stage=f"{zone}_withdraw", linear=True)
    motion.move([*away[:2], TRAVEL_Z], rotation, stage=f"{zone}_clear", linear=True)
    motion.park()


def turn_over(motion, guard):
    center = np.array([*STATIONS["C"].xy, TRAVEL_Z])
    motion.move(center, SIDE, stage="C_transfer", guard=guard)
    axis = SIDE[:, 2]
    start = motion.arm.joints
    for sign in (1, -1):
        try:
            q = start
            path = []
            for angle in np.linspace(0, sign * math.pi, 10)[1:]:
                rotation = cv2.Rodrigues(axis * angle)[0] @ SIDE
                q = motion.controller.inverse_kinematics(center, rotation, q)
                path.append(q)
            motion.preflight(path, motion.arm.aperture)
        except ValueError:
            continue
        motion.follow(path, "C_turn_over", guard)
        return
    raise MotionFault("C: no physically clear wrist turnover")


def insert(motion, offset, guard, recheck, station=STATIONS["D"]):
    arm = motion.arm
    shift = DOWN @ offset
    nominal = np.array([*station.xy, station.z + HEIGHT / 2 + .0006])
    seated = nominal - shift
    above = seated + np.array([0., 0., SHAFT_HEIGHT + .013])
    motion.move([*seated[:2], TRAVEL_Z], DOWN, stage="D_transfer", guard=guard)
    motion.move(above, DOWN, stage="D_approach", linear=True, guard=guard)
    recent = recheck()
    if np.linalg.norm(recent - offset) > .0025:
        raise MotionFault("D: transport shifted the bearing beyond the recheck allowance")
    seated = nominal - DOWN @ recent
    above = seated + np.array([0., 0., SHAFT_HEIGHT + .013])
    motion.move(above, DOWN, stage="D_align", linear=True, guard=guard)
    motion.settle(.30, "D_tare", guard)
    reference = arm.wrench.copy()
    streak = 0
    peak_force = 0.

    def insertion_guard():
        nonlocal streak, peak_force
        guard()
        difference = arm.wrench - reference
        force = float(np.linalg.norm(difference[:3]))
        torque = float(np.linalg.norm(difference[3:]))
        peak_force = max(peak_force, force)
        streak = streak + 1 if force > 1.75 or torque > .085 else 0
        if not np.isfinite(difference).all() or force > 5 or streak >= 12:
            raise ContactStop(f"D: wrist feedback stop ({force:.2f} N, {torque:.3f} N m)")

    try:
        for step in np.linspace(above, seated, 12)[1:]:
            motion.move(step, DOWN, stage="D_insert", guard=insertion_guard, tolerance=.0009)
    except ContactStop:
        # Recover along the same vertical approach and keep the jaws loaded.
        desired = np.array([*arm.tcp[:2], above[2]])
        motion.move(desired, DOWN, stage="D_retreat_held", linear=True, guard=guard)
        raise
    motion.grip(OPEN, stage="D_release")
    if arm.gripping() or arm.aperture < .033:
        raise MotionFault("D: failed to release")
    motion.move(above, DOWN, stage="D_withdraw", linear=True)
    motion.park()
    return peak_force
