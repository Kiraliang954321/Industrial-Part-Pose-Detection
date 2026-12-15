"""Downstream-first, capacity-one dispatch on the owner's deterministic clock."""

from ..motion import MotionFault
from ..ownership import TransferFault
from .traffic import Traffic


class Scheduler:
    def __init__(self, flow, parallel):
        self.flow = flow
        self.parallel = parallel
        self.traffic = Traffic(flow.cell)
        self.routines = {}
        self.pending = {}
        self.active = {}
        self.waiting = {}
        self.queues = {}

    def _queue(self, arm, job, reason=None):
        previous = self.queues.get(arm)
        if previous and (previous[0] is not job or previous[1] != reason):
            previous_job, cause, start = self.queues.pop(arm)
            self.flow.emit("wait_end", previous_job, arm=arm, resource=cause,
                           wait_s=self.flow.now - start)
        if reason and arm not in self.queues:
            self.queues[arm] = job, reason, self.flow.now
            self.flow.emit("backpressure", job, arm=arm, resource=reason)

    def _start(self, arm, state, routine, keys):
        f = self.flow
        if arm in self.routines:
            return
        job = next((j for j in f.jobs if j.state == state), None)
        if job is None:
            return
        if self.routines and not self.parallel:
            self._queue(arm, job, "SERIAL")
            return
        downstream = {"R1": "I", "R2": "B"}.get(arm)
        if downstream and f.slots[downstream].state != "EMPTY":
            self._queue(arm, job, downstream)
            return
        if arm == "R3":
            keys = (*keys, job.recipe.fixture)
        if not f.resources.acquire(arm, keys):
            self._queue(arm, job, next(key for key in keys if key in f.resources.holders))
            return
        self._queue(arm, job)
        f.current[arm] = job
        self.routines[arm] = routine(job)
        f.emit("acquired", job, arm=arm, keys=keys)

    def _dispatch(self):
        f = self.flow
        self._start("R3", "B_READY", f.apply, ("B", "X23", "OUT", "Q3"))
        self._start("R2", "I_READY", f.orient, ("I", "X12", "C", "B", "X23", "Q2"))
        self._start("R1", "PENDING", f.feed, ("A", "I", "X12"))

    def _next_segments(self):
        f = self.flow
        for arm, routine in list(self.routines.items()):
            if arm in self.active or arm in self.pending:
                continue
            segment = next(routine, None)
            if segment is None:
                f.unlock(arm, f.resources.owned(arm))
                del self.routines[arm]
                del f.current[arm]
                continue
            if segment.arm.name != arm:
                raise TransferFault("action attempted to cross actuator ownership")
            self.pending[arm] = (segment, self.traffic.plan(segment))

    def _commit(self):
        f = self.flow
        for arm in ("R3", "R2", "R1"):
            if arm not in self.pending:
                continue
            segment, sweep = self.pending[arm]
            blocker = self.traffic.blocker(arm, sweep)
            if blocker is not None:
                if arm not in self.waiting:
                    f.emit("path_wait", f.current[arm], arm=arm, blocker=blocker, stage=segment.name)
                    self.waiting[arm] = f.now
                if f.now - self.waiting[arm] > 12.:
                    raise MotionFault(f"{arm}: swept path blocked by {blocker}")
                continue
            if arm in self.waiting:
                f.emit("path_resumed", f.current[arm], arm=arm, wait_s=f.now - self.waiting.pop(arm))
            del self.pending[arm]
            self.active[arm] = segment
            self.traffic.committed[arm] = sweep
            f._stage("stage", arm, stage=segment.name, loaded=segment.loaded,
                     samples=len(segment.targets))

    def run(self):
        f = self.flow
        while True:
            self._next_segments()
            self._dispatch()
            self._next_segments()
            self._commit()
            if not self.active:
                if self.routines or any(j.state not in ("COMPLETE", "REJECTED", "DEFERRED")
                                        for j in f.jobs):
                    raise MotionFault("no safe progress with current locks or swept paths")
                return
            # Readiness can only change at a segment boundary. Every active
            # segment contributes exactly one command to the same physical step.
            running = tuple(self.active.values())
            watches = [f.arms[arm].watch for arm in self.waiting if f.arms[arm].watch]
            while True:
                f.clock.step(running)
                for watch in watches:
                    watch()
                if any(segment.done for segment in running):
                    break
            for segment in running:
                if segment.done:
                    arm = segment.arm.name
                    del self.active[arm]
                    del self.traffic.committed[arm]
                    f.emit("stage_end", f.current[arm], arm=arm, stage=segment.name,
                           steps=segment.cursor, interrupted=segment.interrupted)
