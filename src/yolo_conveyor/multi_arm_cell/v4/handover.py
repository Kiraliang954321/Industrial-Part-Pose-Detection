"""Single job, serial motion. Both grippers remain active in one V2 Clock."""

import numpy as np
import mujoco

from yolo_conveyor.simulation.panda_scene import HOME

from ..handling import GripWatch, SIDE, TURNED
from ..motion import DOWN, MotionFault
from ..observation import Uncertain
from ..v2.actions import Actions
from ..v2.clock import Clock
from ..v2.inspection import consistent
from ..v2.perception import Vision
from ..v2.recipes import RECIPES, STATIONS, TRAVEL_Z

MEET = np.array([*STATIONS["I"].xy, TRAVEL_Z])
TARGET = np.array([*STATIONS["C"].xy, TRAVEL_Z])
DWELL = .120


def choose(policy, pose):
    if not pose.pickable or pose.face not in ("front", "back"):
        raise Uncertain("requires one observable flat part")
    if policy == "C":
        # Face-up needs the top grasp. A back face needs a side grasp to flip.
        return "B" if pose.face == "back" else "A"
    if policy not in ("A", "B"):
        raise ValueError(policy)
    return policy


def check_pair(cell, a, b, recipe):
    """Check the approach, jaw transitions and donor exit before bringing R2 in.

    Encoder-only scratch world. Free bodies stay at compile defaults. Check
    the paired actual link geometry because both TCPs must reach the same part.
    """
    d = mujoco.MjData(cell.model)
    for robot in cell.arms.values():
        d.qpos[robot.arm_qpos] = robot.joints
        d.qpos[robot.finger_qpos] = robot.data.qpos[robot.finger_qpos]

    def sweep(indices, goal, step):
        start = d.qpos[indices].copy()
        samples = int(np.ceil(np.max(abs(goal - start)) / step)) + 2
        for q in np.linspace(start, goal, samples):
            d.qpos[indices] = q
            mujoco.mj_fwdPosition(cell.model, d)
            reason = cell.collision(d)
            if reason:
                raise MotionFault(f"paired preflight: {reason}")

    entry = np.linspace(MEET + [.100, 0, 0], MEET, 9)
    exit_path = np.linspace(MEET, MEET + [0, 0, .075], 7)[1:]
    sweep(b.arm.finger_qpos, recipe.opening, .001)
    for q in b._plan(entry, SIDE):
        sweep(b.arm.arm_qpos, q, .015)
    sweep(b.arm.finger_qpos, recipe.clamp, .0005)
    sweep(a.arm.finger_qpos, recipe.opening, .0005)
    for q in [*a._plan(exit_path, DOWN), HOME]:
        sweep(a.arm.arm_qpos, q, .015)


class Trial:
    def __init__(self, cell, event, snapshot):
        self.cell = cell
        self.a, self.b = (Actions(cell.arms[key]) for key in ("R1", "R2"))
        self.vision = Vision(cell.capture, cell.calibration)
        self.event, self.snapshot = event, snapshot
        self.clock = Clock(cell, event, self.monitor)
        self.run = self.clock.run
        self.airborne = False
        self.required = ()
        self.pads = set(self.a.arm.pads + self.b.arm.pads)

    def monitor(self, segments):
        # The stationary holder also needs feedback while the other arm moves.
        for motion in (self.a, self.b):
            if motion.watch is not None and segments[0].arm is not motion.arm:
                motion.watch()
        if self.airborne:
            for contact in self.cell.data.contact:
                x, y = contact.geom
                if x in self.cell.part_geoms or y in self.cell.part_geoms:
                    other = y if x in self.cell.part_geoms else x
                    if other not in self.pads and contact.dist <= 0:
                        raise MotionFault("unexpected part contact in air")
        if any(not arm.gripping() for arm in self.required):
            raise MotionFault("continuous grip confirmation interrupted")

    def dwell(self, label, *arms):
        self.required = arms
        self.run(self.b.settle(DWELL, label))
        self.required = ()
        self.event("confirmed", phase=label, duration_s=DWELL)
        self.snapshot(label)

    def observe(self, zone, expected=None):
        poses = []
        for i in range(3):
            if i:
                self.run(self.b.settle(.04, "frame_interval"))
            if zone == "A":
                found = self.vision.scan()
                if len(found) != 1:
                    raise Uncertain("single job requires exactly one candidate")
                pose = found[0]
            else:
                if not self.cell.supported(zone):
                    raise MotionFault(f"{zone}: no support")
                pose = self.vision.inspect(zone)
            self.event("observation", zone=zone, recipe=pose.recipe, face=pose.face,
                       xyz=list(pose.xyz), quality=pose.quality, reason=pose.reason)
            if not pose.pickable or (expected and pose.recipe != expected.name):
                raise Uncertain(f"{zone}: rejected or changed recipe")
            poses.append(pose)
        if not consistent(poses):
            raise Uncertain(f"{zone}: unstable observation")
        return poses[-1]

    def air(self, recipe):
        a, b = self.a, self.b
        self.airborne = True
        self.run(a.move(MEET, stage="air_transfer", speed_limit=.32))
        check_pair(self.cell, a, b, recipe)
        self.event("paired_path_clear")
        self.dwell("donor", a.arm)
        self.run(b.move(MEET + [.100, 0, 0], SIDE, stage="standby", opening=recipe.opening))
        self.run(b.move(MEET, SIDE, stage="approach", linear=True))
        self.run(b.grip(recipe.clamp, stage="contact"))
        self.dwell("shared", a.arm, b.arm)
        b.watch = GripWatch(b.arm)
        self.required = (b.arm,)
        self.run(a.release(recipe, "air"))
        self.dwell("receiver", b.arm)
        self.run(a.move(MEET + [0, 0, .075], stage="withdraw", linear=True))
        self.run(a.park())
        self.dwell("clear", b.arm)
        self.airborne = False

    def execute(self, policy):
        a, b = self.a, self.b
        self.run(a.settle(.4, "ready"))
        pose = self.observe("A")
        recipe = RECIPES[pose.recipe]
        branch = choose(policy, pose)
        self.event("choice", branch=branch, face=pose.face)
        self.run(a.pick(pose.xyz, recipe, "A"))
        if branch == "A":
            self.run(a.place(STATIONS["I"], recipe, "I"))
            pose = self.observe("I", recipe)
            if pose.face not in ("front", "back"):
                raise Uncertain("I: non-flat part")
            self.run(b.pick(pose.xyz, recipe, "I"))
            self.dwell("clear", b.arm)
            if pose.face == "back":
                self.run(b.place(STATIONS["C"], recipe, "C"))
                pose = self.observe("C", recipe)
                if pose.face != "back":
                    raise Uncertain("C: unexpected face before flip")
                self.run(b.pick(pose.xyz, recipe, "C", SIDE))
        else:
            self.air(recipe)

        if branch == "B" or pose.face == "back":
            self.run(b.move(TARGET, SIDE, stage="side_carry"))
            if pose.face == "back":
                self.run(b.flip())
            rotation = TURNED if pose.face == "back" else SIDE
            self.run(b.place(STATIONS["C"], recipe, "C", rotation))
            pose = self.observe("C", recipe)
            if pose.face != "front":
                raise Uncertain("C: correction not confirmed")
            self.run(b.pick(pose.xyz, recipe, "C"))
        else:
            self.run(b.move(TARGET, DOWN, stage="top_carry"))
        self.dwell("finish", b.arm)
