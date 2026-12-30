"""Optical decisions, physical ownership and manipulations for each pipeline stage."""

import time
from collections import Counter
from dataclasses import asdict, dataclass

import numpy as np

from ..handling import SIDE, TURNED
from ..motion import DOWN, MotionFault
from ..observation import Uncertain
from ..ownership import TransferFault
from .actions import Actions
from .assembly import insert, offset_in_tool
from .clock import Clock
from .correction import aligned, index_rotation, tip_on_table
from .inspection import Inspection, NoCandidate
from .recipes import RECIPES, STATIONS, TRAVEL_Z, Recipe, output, quarantine
from .resources import Resources, Slot
from .scheduler import Scheduler


@dataclass
class Job:
    name: str
    owner: str = "A"
    state: str = "PENDING"
    token: str | None = None
    recipe: Recipe | None = None
    reason: str | None = None
    started: float | None = None
    ended: float | None = None
    last_owner: str | None = None
    last_state: str | None = None


class Pipeline:
    def __init__(self, cell, vision, count, sink, tick=None, reject_recipe=None, parallel=True):
        self.cell = cell
        self.started = time.perf_counter()
        self.sink = sink
        self.inspection = Inspection(vision, self.emit)
        self.arms = {name: Actions(arm) for name, arm in cell.arms.items()}
        self.clock = Clock(cell, self._stage, tick)
        self.jobs = [Job(f"J{i + 1:02d}") for i in range(count)]
        self.slots = {"I": Slot("I", "R1", "R2"), "B": Slot("B", "R2", "R3")}
        self.outputs = Counter()
        self.current = {}
        self.resources = Resources()
        self.scheduler = Scheduler(self, parallel)
        self.hold = None
        self.reject_recipe = reject_recipe

    @property
    def now(self):
        return float(self.cell.data.time)

    def emit(self, event, job=None, **details):
        self.sink({"event": event, "sim_s": self.now, "wall_s": time.perf_counter() - self.started,
                   "job": job.name if job else None, "token": job.token if job else None,
                   "owner": job.owner if job else None, **details})

    def _stage(self, event, arm, **details):
        robot = self.cell.arms[arm]
        self.emit(event, self.current.get(arm), arm=arm, joints=robot.joints.tolist(),
                  tcp=robot.tcp.tolist(), opening=robot.aperture, **details)

    def state(self, job, state, owner):
        job.state = state
        job.owner = owner
        self.emit("state", job, state=state, recipe=job.recipe.name if job.recipe else None)

    def _book(self, job, zone):
        slot = self.slots[zone]
        slot.book(slot.sender, job.name, job.token, job.recipe.revision)
        self.emit("reserved", job, zone=zone, epoch=slot.epoch, revision=slot.revision)

    def unlock(self, arm, keys):
        self.resources.release(arm, keys)
        self.emit("unlocked", self.current[arm], arm=arm, keys=keys)

    def _ready(self, job, zone):
        slot = self.slots[zone]
        arm = self.cell.arms[slot.sender]
        slot.ready(job.name, supported=self.cell.supported(zone),
                   clear=self.cell.clear_of(arm, zone), now=self.now)
        self.state(job, f"{zone}_READY", zone)

    def _claim(self, job, zone, observed):
        slot = self.slots[zone]
        if observed.pose.recipe != job.recipe.name:
            self.emit("recipe_rejected", job, zone=zone, observed=observed.pose.recipe,
                      expected=job.recipe.name, frames=observed.frames)
            raise Uncertain(f"{zone}: recipe conflict with supply observation")
        if zone == "B" and not aligned(observed.pose, 3.):
            raise Uncertain("B: face or tooth datum not confirmed")
        if not self.cell.supported(zone):
            raise TransferFault(f"{zone}: lost support before handoff")
        ticket = slot.authorize(job.name, job.token, job.recipe.revision,
                                observed.frames, observed.timestamp, self.now)
        self.emit("permit", job, zone=zone, ticket=asdict(ticket))
        slot.consume(ticket, slot.receiver, job.name, job.token, job.recipe.revision, self.now)
        self.emit("claimed", job, zone=zone, epoch=slot.epoch, arm=slot.receiver)

    def _exit(self, job, zone, motion, next_zone, *, need_regrasp=False):
        arm = motion.arm
        if not self.cell.clear_of(arm, zone):
            yield from motion.move([*STATIONS[next_zone].xy, TRAVEL_Z], stage=f"{zone}_exit")
        slot = self.slots[zone]
        slot.vacate(job.name, held=arm.gripping(), clear=self.cell.clear_of(arm, zone))
        self.emit("vacated", job, zone=zone, arm=arm.name, epoch=slot.epoch)
        keys = [zone]
        if not need_regrasp:
            keys.append("X12" if zone == "I" else "X23")
        self.unlock(arm.name, keys)
        self.state(job, "ORIENT" if zone == "I" else "APPLY", arm.name)

    def _feed_height(self, selected):
        return selected.xyz[2] - STATIONS["A"].z

    def _feed_rotation(self, selected, rotation):
        return DOWN

    def feed(self, job):
        motion = self.arms["R1"]
        job.started = self.now
        self.state(job, "SCANNING", "A")
        try:
            selected, before, point, rotation = yield from self.inspection.select(motion, job)
        except NoCandidate as exc:
            # No arm downstream can alter A. Keep every unsupplied job in the
            # denominator and let already-accepted work drain without a reset.
            for remaining in self.jobs:
                if remaining is job or remaining.state == "PENDING":
                    remaining.ended = self.now
                    remaining.reason = str(exc)
                    self.state(remaining, "DEFERRED", "A")
            self.emit("deferred", job, reason=str(exc))
            return
        job.token = f"track-{selected.track}"
        job.recipe = RECIPES[selected.recipe]
        self._book(job, "I")
        self.state(job, "R1_PICK", "A")
        yield from motion.pick(point, job.recipe, "A", rotation)
        self.state(job, "FEED", "R1")
        height = self._feed_height(selected)
        yield from motion.place(STATIONS["I"], job.recipe, "I",
                                self._feed_rotation(selected, rotation), height=height)
        if selected.face == "side":
            yield from motion.settle(.65, "I_edge_settle")
        self.inspection.rescan(job, selected, before)
        self._ready(job, "I")

    def _at_c(self, job, rotation):
        motion = self.arms["R2"]
        yield from motion.place(STATIONS["C"], job.recipe, "C", rotation)
        if not self.cell.supported("C"):
            raise MotionFault("C: support unconfirmed")
        self.state(job, "REINSPECT", "C")
        result = yield from self.inspection.observe(motion, job, "C")
        if result.pose.recipe != job.recipe.name:
            raise Uncertain("C: recipe changed")
        return result.pose

    def orient(self, job):
        motion = self.arms["R2"]
        detected = yield from self.inspection.observe(motion, job, "I")
        self._claim(job, "I", detected)
        if detected.pose.face == "side":
            self.state(job, "TIPPING", "I")
            yield from tip_on_table(motion, detected.pose, lambda e, **kw: self.emit(e, job, **kw))
            detected = yield from self.inspection.observe(motion, job, "I")
            if (detected.pose.recipe != job.recipe.name or detected.pose.face not in ("front", "back")
                    or not self.cell.supported("I")):
                raise Uncertain("I: recovery or platen support unconfirmed")
            self.emit("recovered", job, frames=detected.frames)
        yield from self._orient_flat(job, detected)

    def _orient_flat(self, job, detected):
        motion = self.arms["R2"]
        if detected.pose.face not in ("front", "back"):
            raise Uncertain("I: pose outside the flat grasp envelope")
        reject = job.recipe.name == self.reject_recipe
        if not reject:
            self._book(job, "B")
        self.state(job, "R2_PICK", "I")
        yield from motion.pick(detected.pose.xyz, job.recipe, "I")
        need_regrasp = detected.pose.face == "back" and not reject
        yield from self._exit(job, "I", motion, "C", need_regrasp=need_regrasp)
        if reject:
            yield from self.isolate(job, motion, "recipe excluded by work order")
            return
        pose = detected.pose
        if pose.face == "back":
            pose = yield from self._at_c(job, DOWN)
            if pose.face != "back":
                raise Uncertain("C: unexpected face before turnover")
            # Keep the I-C approach clear until a back-facing part has a
            # verified support at C. Only then start the next feeder job.
            self.unlock("R2", ["X12"])
            yield from motion.pick(pose.xyz, job.recipe, "C", SIDE)
            self.state(job, "TURNING", "R2")
            yield from motion.flip()
            self.emit("turned", job)
            pose = yield from self._at_c(job, TURNED)
            if pose.face != "front":
                raise Uncertain("C: correction failed")
            yield from motion.pick(pose.xyz, job.recipe, "C")
            self.state(job, "TRANSFER", "R2")
        yield from self._index_and_place(job, pose)

    def _index_and_place(self, job, pose):
        motion = self.arms["R2"]
        for _ in range(2):
            if aligned(pose, 1.5):
                break
            self.emit("indexing", job, phase_rad=pose.tooth_phase_rad)
            pose = yield from self._at_c(job, index_rotation(pose))
            if pose.face != "front" or pose.tooth_phase_rad is None:
                raise Uncertain("C: tooth datum unconfirmed")
            yield from motion.pick(pose.xyz, job.recipe, "C")
            self.state(job, "TRANSFER", "R2")
        if not aligned(pose, 1.5):
            raise Uncertain("C: phase correction limit reached")
        yield from motion.place(STATIONS["B"], job.recipe, "B")
        self._ready(job, "B")

    def isolate(self, job, motion, reason):
        arm = motion.arm.name
        if not motion.arm.gripping():
            raise MotionFault(f"{arm}: unknown load at isolation")
        if motion.arm.tcp[2] < TRAVEL_Z - .002:
            yield from motion.move([*motion.arm.tcp[:2], TRAVEL_Z], stage="Q_lift", linear=True)
        self.state(job, "ISOLATE", arm)
        dest = quarantine(arm, self.outputs[arm])
        yield from motion.place(dest, job.recipe, "Q")
        if not self.cell.supported("A", xy=dest.xy):
            raise MotionFault("Q: isolation support unconfirmed")
        self.outputs[arm] += 1
        job.ended = self.now
        job.reason = reason
        self.emit("quarantined", job, dest=asdict(dest), reason=reason)
        self.state(job, "REJECTED", "Q")

    _insert = staticmethod(insert)

    def _seated(self, recipe, pose):
        zone = recipe.fixture
        return (pose.recipe == recipe.name and pose.face == "front"
                and self.cell.supported(zone)
                and np.linalg.norm(np.subtract(pose.xyz[:2], STATIONS[zone].xy)) <= .0016)

    def apply(self, job):
        motion = self.arms["R3"]
        recipe = job.recipe
        zone = recipe.fixture
        confirmed = yield from self.inspection.observe(motion, job, "B")
        self._claim(job, "B", confirmed)
        self.state(job, "R3_PICK", "B")
        yield from motion.pick(confirmed.pose.xyz, recipe, "B")
        held = yield from self.inspection.observe(motion, job, "B", held=True)
        offset = offset_in_tool(motion.arm, held.pose)
        yield from self._exit(job, "B", motion, zone)

        def recheck():
            observed = yield from self.inspection.observe(motion, job, zone, held=True)
            return observed.pose

        def log(event, **fields):
            self.emit(event, job, arm="R3", **fields)

        released = yield from self._insert(motion, recipe, offset, recheck, log)
        if not released:
            yield from self.isolate(job, motion, f"{zone}: spindle blocked")
            return
        seated = yield from self.inspection.observe(motion, job, zone)
        if not self._seated(recipe, seated.pose):
            raise Uncertain(f"{zone}: seating unconfirmed")
        self.state(job, "SEATED", zone)
        self.emit("assembly", job, zone=zone, recipe=recipe.name)
        yield from motion.pick(seated.pose.xyz, recipe, f"{zone}_unload")
        self.state(job, "UNLOAD", "R3")
        dest = output(recipe.family, self.outputs[recipe.family])
        yield from motion.place(dest, recipe, "OUT")
        if self.cell.supported(zone) or not self.cell.supported("A", xy=dest.xy):
            raise MotionFault(f"{zone}: unloading or output unconfirmed")
        self.emit("unloaded", job, zone=zone, dest=asdict(dest), family=recipe.family)
        self.outputs[recipe.family] += 1
        job.ended = self.now
        self.state(job, "COMPLETE", "OUT")

    def stop(self, exc):
        self.hold = str(exc)
        grip = {n: a.gripping() for n, a in self.cell.arms.items()}
        active = {job.name: name for name, job in self.current.items()}
        for arm in self.cell.arms.values():
            arm.hold()
        for job in self.jobs:
            if job.state in ("COMPLETE", "REJECTED", "DEFERRED"):
                continue
            job.reason = self.hold
            job.ended = self.now
            job.last_owner, job.last_state = job.owner, job.state
            arm = active.get(job.name)
            owner = job.owner
            if arm and ((self.arms[arm].watch and not grip[arm])
                        or (owner == arm and not grip[arm])
                        or (owner != arm and grip[arm])):
                # Never infer where a dropped load landed. A permit alone
                # cannot make an interrupted pickup a confirmed handover.
                owner = "UNKNOWN"
            self.state(job, "SKIPPED_HOLD" if job.state == "PENDING" else "HOLD", owner)
        self.emit("hold", reason=self.hold, notes=getattr(exc, "__notes__", []),
                  grip=grip, stages={n: s.name for n, s in self.scheduler.active.items()},
                  jobs={j.name: {"owner": j.owner, "last_owner": j.last_owner,
                                 "previous_state": j.last_state} for j in self.jobs},
                  resources=dict(self.resources.holders),
                  slots={n: s.state for n, s in self.slots.items()})

    def run(self):
        try:
            self.clock.run(self.arms["R1"].settle(1.5, "settling"))
            self.emit("settled")
            self.scheduler.run()
        except (MotionFault, TransferFault, Uncertain) as exc:
            self.stop(exc)
