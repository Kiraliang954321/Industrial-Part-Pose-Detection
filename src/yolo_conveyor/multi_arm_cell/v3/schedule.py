"""Overlap inspection with pickup while keeping both physical buffers single-slot."""

from math import dist

from ..config import OPEN
from ..motion import MotionFault
from ..observation import Uncertain
from ..ownership import TransferFault
from ..v2.actions import Actions
from ..v2.correction import aligned, index_rotation
from ..v2.recipes import RECIPES, STATIONS, TRAVEL_Z
from ..v2.scheduler import Scheduler


def correction_cost(pose):
    """Relative R2 work from a confirmed RGB candidate, never a stock label."""
    if pose.face == "back":
        return 4 if RECIPES[pose.recipe].teeth else 3
    if pose.face == "side":
        return 2
    return 0 if aligned(pose, 1.5) else 1


class TransitActions(Actions):
    """Keep approach speeds; shorten only the stationary tail of transit moves."""

    def _path(self, solutions, stage, **kwargs):
        if (stage in ("C_approach", "park") and self.watch is None and len(solutions) == 1
                and kwargs.get("duration") is None):
            travel = max(abs(solutions[0] - self.arm.joints))
            # Long empty wrist turns can cruise at the existing 1.55 rad/s
            # limit between two constant-acceleration ramps. Keep the full
            # settling tail and the original path for all loaded motions.
            if travel > 1.45:
                kwargs.update(duration=travel / 1.55 + .62, ramp_s=.62)
                return super()._path(solutions, stage, **kwargs)
        if (stage.endswith(("_approach", "_pregrasp", "_withdraw", "_exit"))
                or stage in ("D_camera_clear", "OUT_standby", "park", "B_transfer", "I_transfer")):
            # The inherited move() and park() still enforce their original
            # post-move errors. Leave every grip, support and sensor dwell intact.
            kwargs.setdefault("settle", .33)
        return super()._path(solutions, stage, **kwargs)


class AssemblyActions(Actions):
    """Withdraw sideways for seating photographs instead of two trips via HOME."""

    def park(self):
        if self.watch is not None or self.arm.gripping():
            raise MotionFault("R3: park with unconfirmed release")
        x, y, z = self.arm.tcp
        if abs(z - TRAVEL_Z) > .002:
            raise MotionFault("R3: parking before vertical withdrawal")
        if any(dist((x, y), STATIONS[r.fixture].xy) < .005 for r in RECIPES.values()):
            # D1/D2/D3 use the same camera layout. Move away from both
            # oblique views (+X and +Y) and clear the overhead optical axis.
            yield from self.move([x - .085, y - .075, TRAVEL_Z],
                                 stage="D_camera_clear", opening=OPEN)
        else:
            # Stand by on the output side of the shared B approach.
            yield from self.move([.625, .04, TRAVEL_Z], stage="OUT_standby", opening=OPEN)
            if not self.cell.clear_of(self.arm, "B"):
                raise MotionFault("R3: standby encroached on B")


class CompactAssemblyActions(TransitActions, AssemblyActions):
    """After unloading, use the clear top of the withdrawal as the next departure."""

    def park(self):
        _, y, z = self.arm.tcp
        if (y > .12 and abs(z - TRAVEL_Z) < .002 and self.watch is None
                and not self.arm.gripping() and self.cell.clear_of(self.arm, "B")):
            return
        yield from super().park()


class SchedulerV3(Scheduler):
    def _start(self, arm, state, routine, keys):
        f = self.flow
        if (arm == "R1" and self.parallel and arm not in self.routines
                and "R2" in self.routines and f.direct_transfer
                and f.current["R2"].state == "R2_PICK"):
            # Work in A alone while R2 lifts a confirmed, aligned load.
            # No right to enter I is implied by this dispatch.
            handoff = f.slots["I"]
            if (handoff.state != "CLAIMED" or handoff.lease.job != f.current["R2"].name
                    or any(f.resources.holders.get(key) != "R2" for key in ("I", "X12"))):
                raise TransferFault("R2: I ownership inconsistent with active pickup")
            job = next((j for j in f.jobs if j.state == state), None)
            if job is None or not f.resources.acquire(arm, ("A",)):
                return
            self._queue(arm, job)
            f.current[arm] = job
            self.routines[arm] = routine(job)
            f.emit("acquired", job, arm=arm, keys=["A"])
            f.emit("early_feed", job, previous=f.current["R2"].name)
            return
        slot = f.slots["B"]
        # R3 must first consume a fresh permit. Until it exits, R2 can use
        # the I-to-C path only, without a reservation for B or its crossing.
        if (arm != "R2" or not self.parallel or arm in self.routines
                or "R3" not in self.routines or slot.state != "CLAIMED"):
            return super()._start(arm, state, routine, keys)
        if (not slot.lease or slot.lease.job != f.current["R3"].name
                or any(f.resources.holders.get(key) != "R3" for key in ("B", "X23"))):
            raise TransferFault("R3: B ownership inconsistent with active pickup")
        job = next((j for j in f.jobs if j.state == state), None)
        if job is None:
            return
        keys = tuple(key for key in keys if key not in ("B", "X23"))
        if not f.resources.acquire(arm, keys):
            self._queue(arm, job, next(key for key in keys if key in f.resources.holders))
            return
        self._queue(arm, job)
        f.current[arm] = job
        self.routines[arm] = routine(job)
        f.emit("acquired", job, arm=arm, keys=keys)
        f.emit("early_inspection", job, previous=slot.lease.job)


class ScheduleMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.scheduler = SchedulerV3(self, self.scheduler.parallel)
        self.arms["R3"] = AssemblyActions(self.cell.arms["R3"])
        if not getattr(self.cell, "baseline", False):
            self.inspection.priority = self._priority
            self.arms["R2"] = TransitActions(self.cell.arms["R2"])
            self.arms["R3"] = CompactAssemblyActions(self.cell.arms["R3"])
        self.pending_b = None
        self.direct_transfer = False
        self.index_crossing = False

    def _priority(self, pose, job):
        # Fill B quickly, then overlap longer rework with R3 insertion. As a
        # tie-break retain V2 isolation and optical quality. Candidate checks,
        # reachability and actual pickup are unchanged in both scheduling modes.
        cost = correction_cost(pose)
        return (-cost if job is self.jobs[0] else cost,
                min(pose.clearance or .04, .03), pose.quality)

    def _orient_flat(self, job, detected):
        self.direct_transfer = aligned(detected.pose, 1.5)
        try:
            yield from super()._orient_flat(job, detected)
        finally:
            self.direct_transfer = False

    def _index_and_place(self, job, pose):
        # After turning over, the fresh C photograph provides the phase.
        # Rotate during the loaded transfer, then inspect the supported result
        # at B before publishing it. R3 still needs its own later permit.
        if (job.state != "TRANSFER" or getattr(self.cell, "baseline", False)
                or getattr(self.cell, "datum", False) or aligned(pose, 1.5)):
            yield from super()._index_and_place(job, pose)
            return
        motion = self.arms["R2"]
        rotation = index_rotation(pose)
        self.emit("indexing", job, phase_rad=pose.tooth_phase_rad, destination="B")
        yield from motion.place(STATIONS["B"], job.recipe, "B", rotation)
        if not self.cell.supported("B"):
            raise MotionFault("B: indexing support unconfirmed")
        evidence = yield from self.inspection.observe(motion, job, "B")
        if evidence.pose.recipe != job.recipe.name or not aligned(evidence.pose, 3.):
            raise Uncertain("B: transfer indexing unconfirmed")
        self._ready(job, "B")

    def _at_c(self, job, rotation):
        pose = yield from super()._at_c(job, rotation)
        # During front-face indexing, hold X12 until the C approach has
        # priority over the next I transfer. Back-face turnover uses the
        # original release point in _orient_flat.
        if self.index_crossing:
            self.unlock("R2", ["X12"])
            self.index_crossing = False
        return pose

    def feed(self, job):
        for segment in super().feed(job):
            if segment.name.startswith("I_") and self.resources.holders.get("I") != "R1":
                start = self.now
                while self.slots["I"].state != "EMPTY" or not self.resources.acquire("R1", ("I", "X12")):
                    if self.now - start > 4.:
                        raise MotionFault("R1: I exit timeout")
                    yield from self.arms["R1"].settle(.05, "A_stabilize")
                self.emit("acquired", job, arm="R1", keys=["I", "X12"])
                super()._book(job, "I")
            yield segment

    def _book(self, job, zone):
        if zone == "I" and self.resources.holders.get("I") != "R1":
            if self.resources.holders.get("A") != "R1" or self.current.get("R1") is not job:
                raise TransferFault("R1: early pickup without ownership")
            return
        if zone == "B" and self.resources.holders.get("B") != "R2":
            if self.pending_b is not None or self.current.get("R2") is not job:
                raise TransferFault("R2: overlapping requests for B")
            self.pending_b = job
            return
        super()._book(job, zone)

    def _exit(self, job, zone, motion, next_zone, *, need_regrasp=False):
        if zone == "I":
            self.index_crossing = (not need_regrasp and not self.direct_transfer
                                   and job.recipe.name != self.reject_recipe)
            need_regrasp |= self.index_crossing
        yield from super()._exit(job, zone, motion, next_zone, need_regrasp=need_regrasp)
        if zone != "I" or self.pending_b is None:
            return
        if self.pending_b is not job or next_zone != "C" or motion.arm.name != "R2":
            raise TransferFault("R2: invalid deferred handoff")
        start = self.now
        keys = ("B", "X23")
        # Keep the grip watchdog armed over C. This is a bounded wait, not
        # a second buffer slot: only a confirmed R3 exit can unlock B.
        while self.slots["B"].state != "EMPTY" or not self.resources.acquire("R2", keys):
            if self.now - start > 4.:
                raise MotionFault("R2: B exit timeout")
            self.scheduler._queue("R2", job, "B")
            yield from motion.settle(.05, "C_stabilize")
        self.scheduler._queue("R2", job)
        self.emit("acquired", job, arm="R2", keys=keys)
        self.pending_b = None
        super()._book(job, "B")
