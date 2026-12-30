"""Wrist-force controlled insertion on the tighter bearing arbor."""

import numpy as np

from ..v2.assembly import insert
from ..v2.recipes import SHAFT_HEIGHT

SHAFT_RADIUS = .0041
TARGET_N = .55
BAND_N = .08
DWELL_S = .15
FEED_M_S = .0008


def precision_shaft(world):
    """8.2 mm shaft in the nominal 9 mm bore, retaining actual contact."""
    shaft = world.find("geom[@name='shaft_D1']")
    shaft.set("size", f"{SHAFT_RADIUS} {SHAFT_HEIGHT / 2}")


def score_seat(cell, body, event):
    """Measure actual force on the bearing land before opening either jaw."""
    m, d = cell.model, cell.data
    load = 0.
    for index, (a, b) in enumerate(d.contact.geom):
        if a == cell.support["D1"]:
            a, b = b, a
        if b == cell.support["D1"] and m.geom_bodyid[a] == body:
            wrench = np.empty(6)
            cell.mj.mj_contactForce(m, d, index, wrench)
            load += float(wrench[0])
    # The wrist was tared while already carrying the bearing. Its change
    # measures the full seat reaction. The additional push excludes gravity.
    net = float(load - m.body_mass[body] * abs(m.opt.gravity[2]))
    return {"seat_load_n": load, "net_n": net, "target_n": TARGET_N, "wrist_n": event["axial_n"],
                "dwell_s": event["dwell_s"], "passed": bool(
                    abs(load - TARGET_N) <= BAND_N and event["dwell_s"] >= DWELL_S
                    and abs(load - event["axial_n"]) <= .05
                    and abs(event["axial_n"] - TARGET_N) <= BAND_N)}


class ForceFeed:
    """Bounded axial admittance over a preflighted vertical IK path."""

    def __init__(self, motion, guard, goal, emit):
        self.arm, self.name, self.loaded = motion.arm, "D1_insert", True
        self.guard = self.check
        self.watch = guard
        self.emit = emit
        self.dt = motion.dt
        self.start = self.arm.tcp
        self.seat_z = goal[2] - .0006
        bottom = np.array([*goal[:2], self.seat_z - .001])
        self.travel = float(self.start[2] - bottom[2])
        ik = motion._plan(np.linspace(self.start, bottom, 33)[1:], self.arm.rotation)
        motion.preflight(ik, self.arm.aperture)
        self.path = np.vstack([self.arm.joints, *ik])
        self.targets = motion._path(ik, self.name, duration=self.travel / FEED_M_S).targets
        self.cursor = 0
        self.elapsed = self.position = self.filtered = self.dwell = self.next_log = 0.
        self.done = False
        self.interrupted = False

    def command(self):
        error = TARGET_N - self.filtered
        velocity = float(np.clip(.002 * error, -FEED_M_S, FEED_M_S))
        self.position = np.clip(self.position + self.dt * velocity, 0., self.travel)
        index = (len(self.path) - 1) * self.position / self.travel
        i = min(int(index), len(self.path) - 2)
        q = self.path[i] + (index - i) * (self.path[i + 1] - self.path[i])
        self.arm.data.ctrl[self.arm.arm_actuators] = q
        self.cursor += 1
        self.elapsed += self.dt

    def check(self):
        blocked = self.watch()
        reaction = float(self.arm.wrench[2] - self.watch.tare[2])
        self.filtered += self.dt / .012 * (reaction - self.filtered)
        gap = float(self.arm.tcp[2] - self.seat_z)
        early = self.filtered > .25 and gap > .00065
        in_band = abs(self.filtered - TARGET_N) <= BAND_N and abs(gap) <= .00065
        self.dwell = self.dwell + self.dt if in_band else 0.
        self.watch.blocked = blocked or early or self.elapsed > self.travel / FEED_M_S + 2.
        self.done = self.watch.blocked or self.dwell >= DWELL_S
        if self.elapsed >= self.next_log or self.done:
            self.emit("force_sample", axial_n=self.filtered, target_n=TARGET_N, gap_mm=1000 * gap,
                      dwell_s=self.dwell, blocked=self.watch.blocked)
            self.next_log = self.elapsed + .025
        if self.done and not self.watch.blocked:
            self.emit("force_seated", axial_n=self.filtered, dwell_s=self.dwell)
        return self.watch.blocked


class ForceMotion:
    """Keep the standard optical compensation, guarded retreat and extraction."""

    def __init__(self, motion, emit):
        self.motion = motion
        self.emit = emit

    def __getattr__(self, name):
        return getattr(self.motion, name)

    def move(self, point, **kwargs):
        if kwargs["stage"] == "D1_insert":
            yield ForceFeed(self.motion, kwargs["guard"], point, self.emit)
        else:
            yield from self.motion.move(point, **kwargs)


def seat_with_feedback(motion, recipe, offset, recheck, emit):
    return insert(ForceMotion(motion, emit), recipe, offset, recheck, emit, entry_clearance=.009)
