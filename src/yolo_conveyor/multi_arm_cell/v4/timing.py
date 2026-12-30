"""One matched delay and one empty-arm overlap for the carrier experiment."""

from ..motion import MotionFault
from ..v2.actions import Actions
from ..v2.traffic import Traffic
from .cooperative import CooperativeTrial
from .gears import GearTrial

# Time from indexing to transfer in cooperative-02, fixed before the new runs.
WAIT_S = 8.537


class WaitTrial(GearTrial):
    def mount(self):
        # Keep R2's last setpoints untouched, as when R3 presents the carrier.
        idle = Actions(self.cell.arms["R3"])
        yield from idle.settle(WAIT_S, "matched_wait")
        yield from super().mount()


class EarlyTrial(CooperativeTrial):
    """Only overlap the first empty R3 approach with R2's first return from C."""

    def __init__(self, *args):
        super().__init__(*args)
        self.presentation = self.present()
        self.started = False
        self.run = self.run_with_approach

    def run_with_approach(self, routine):
        for segment in routine:
            if self.started or segment.arm is not self.b.arm or segment.name != "park":
                self.clock.run((segment,))
                continue
            if segment.loaded or self.b.watch is not None or self.b.arm.gripping():
                raise MotionFault("R2 must release before concurrent return")
            ready = next(self.presentation)
            if ready.name != "carrier_ready" or ready.loaded or ready.arm is not self.c.arm:
                raise MotionFault("expected empty R3 approach")
            traffic = Traffic(self.cell)
            pair = (segment, ready)
            traffic.committed = {s.arm.name: traffic.plan(s) for s in pair}
            for arm, path in traffic.committed.items():
                blocker = traffic.blocker(arm, path)
                if blocker:
                    raise MotionFault(f"concurrent return: {arm} blocked by {blocker}")
            self.started = True
            for s in pair:
                self.event("stage", arm=s.arm.name, stage=s.name, loaded=s.loaded)
            while active := tuple(s for s in pair if not s.done):
                self.clock.step(active)
            self.event("approach_complete", overlap_steps=min(s.cursor for s in pair))

    def mount(self):
        if not self.started:
            raise MotionFault("missing R3 approach")
        # Resume the original TCP check, grasp and optical correction after indexing.
        yield from self.presentation
        yield from GearTrial.mount(self)
