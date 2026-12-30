"""Recipe-specific, unkeyed slip fit with encoder-relative visual compensation."""

import numpy as np

from ..motion import DOWN, MotionFault
from .recipes import HOLD_HEIGHT, STATIONS, TRAVEL_Z

FEED_M_S = .0008
ENTRY_CLEARANCE = .0115


class ContactGuard:
    def __init__(self, motion, emit):
        self.arm = motion.arm
        self.grip = motion.watch
        self.emit = emit
        self.tare = self.arm.wrench.copy()
        self.peak_force = 0.
        self.peak_torque = 0.
        self.streak = 0
        self.next_sample = 0.
        self.blocked = False

    def __call__(self):
        self.grip()
        delta = self.arm.wrench - self.tare
        if not np.isfinite(delta).all():
            raise MotionFault("wrist sensor invalid")
        force = float(np.linalg.norm(delta[:3]))
        torque = float(np.linalg.norm(delta[3:]))
        self.peak_force = max(force, self.peak_force)
        self.peak_torque = max(torque, self.peak_torque)
        self.streak = self.streak + 1 if force > 1.75 or torque > .085 else 0
        self.blocked = force > 5 or self.streak >= 12
        if self.arm.data.time >= self.next_sample or self.blocked:
            self.emit("wrist", delta=delta.tolist(), force_n=force, torque_nm=torque,
                      tcp=self.arm.tcp.tolist(), blocked=self.blocked)
            self.next_sample = self.arm.data.time + .04
        return self.blocked


def offset_in_tool(arm, held):
    if held.face != "front" or not arm.gripping():
        raise MotionFault("in-hand face or grasp unconfirmed")
    offset = arm.rotation.T @ (np.asarray(held.xyz) - arm.tcp)
    if np.linalg.norm(offset) > .004:
        raise MotionFault("in-hand displacement outside allowance")
    return offset


def insert(motion, recipe, offset, recheck, emit, *, entry_clearance=ENTRY_CLEARANCE,
           guard_factory=ContactGuard):
    zone = recipe.fixture
    station = STATIONS[zone]
    nominal = np.array([*station.xy, station.z + recipe.height / 2 + .0006])
    approach = nominal - DOWN @ offset + [0., 0., HOLD_HEIGHT]
    high = np.array([*approach[:2], TRAVEL_Z])
    if np.linalg.norm(motion.arm.tcp - high) > .002:
        yield from motion.move(high, stage=f"{zone}_transfer")
    yield from motion.move(approach, stage=f"{zone}_approach", linear=True)
    observed = yield from recheck()
    recent = offset_in_tool(motion.arm, observed)
    emit("shift_check", shift_mm=float(1000 * np.linalg.norm(recent - offset)), limit_mm=2.5)
    if np.linalg.norm(recent - offset) > .0025:
        raise MotionFault(f"{zone}: in-hand shift exceeds compensation range")
    goal = nominal - DOWN @ recent
    above = goal + [0., 0., HOLD_HEIGHT]
    emit("compensation", first_m=offset.tolist(), entry_m=recent.tolist(), target=goal.tolist())
    yield from motion.move(above, stage=f"{zone}_align", linear=True)
    yield from motion.move(goal + [0., 0., entry_clearance], stage=f"{zone}_preinsert",
                           linear=True, duration=.65)
    yield from motion.settle(.25, f"{zone}_tare")
    guard = guard_factory(motion, emit)
    # Bound the commanded travel during a 100 ms servo lag plus the 12 ms
    # force filter to <0.1 mm. Both scheduling policies use the same feed.
    yield from motion.move(goal, stage=f"{zone}_insert", feed_m_s=FEED_M_S,
                           tolerance=.0009, guard=guard)
    if guard.blocked:
        yield from motion.move([*motion.arm.tcp[:2], above[2]],
                               stage=f"{zone}_retreat_held", linear=True)
        emit("blocked", zone=zone, peak_n=guard.peak_force, peak_nm=guard.peak_torque)
        return False
    yield from motion.release(recipe, zone)
    yield from motion.move([*above[:2], TRAVEL_Z], stage=f"{zone}_withdraw", linear=True)
    yield from motion.park()
    emit("released", zone=zone, peak_n=guard.peak_force, peak_nm=guard.peak_torque)
    return True
