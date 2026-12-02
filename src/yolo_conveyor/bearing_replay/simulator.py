"""Replay scene + mock arm. Fault injection is outside recognition and policy."""

from dataclasses import replace
import math

from .contracts import FlipCommand, MotionReceipt, SourceStamp
from .fixtures import Clip, decode_clip


class DiskReplaySource:
    """Initial segment first; placed segment inaccessible until simulated retreat.

    The two segments share one declared acquisition clock/identity. AVI indices
    restart at zero; logical acquisition numbers do not (except injected faults).
    """

    def __init__(self, before: Clip, placed: Clip):
        self.before, self.placed = before, placed
        self.acquire_calls = 0
        self.decoded_packets = []
        self._initial_taken = False
        self._retreated = False
        self._placed_taken = False

    def acquire(self, count: int, *, timeout_s: float):
        if count != 3 or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("replay reads exactly three frames with a positive timeout")
        self.acquire_calls += 1
        if not self._initial_taken:
            packets = decode_clip(self.before)
            self._initial_taken = True
        elif self._retreated and not self._placed_taken:
            packets = decode_clip(self.placed)
            self._placed_taken = True
        else:
            return ()
        self.decoded_packets.extend(packets)
        return packets

    def flip_and_retreat(self, command: FlipCommand) -> SourceStamp:
        if self._retreated or not self._initial_taken or command.observed != self.before.packet_stamps[-1]:
            raise RuntimeError("scene cannot execute another flip or retreat before initial acquisition")
        self._retreated = True
        # Simulated motion spans t=.2.. .5. Frame 5 is the retreat/drain watermark;
        # the placed segment's canonical acquisitions are frames 6,7,8 at .6,.7,.8.
        return SourceStamp(command.observed.source_id, 5, .5)


class MockArm:
    """Bounded virtual-time adapter, using the same execute port as future hardware.

    A timeout means UNKNOWN motion state, not a safe retry. Remember requests and
    terminal errors, and forbid another command ID for the same job. No sleep,
    serial, PWM, HTTP, hardware import, or recognition output is involved.
    """

    def __init__(self, source: DiskReplaySource, *, timeout=False, receipt_fault: str = ""):
        self.source, self.timeout, self.receipt_fault = source, timeout, receipt_fault
        self.execution_count = 0
        self.acknowledgements = []
        self._requests: dict[str, FlipCommand] = {}
        self._receipts: dict[str, MotionReceipt] = {}
        self._failed: set[str] = set()
        self._jobs: set[str] = set()

    def execute(self, command: FlipCommand) -> MotionReceipt:
        if command.command_id in self._requests:
            if command != self._requests[command.command_id]:
                raise ValueError("command ID conflict; no motion executed")
            if command.command_id in self._failed:
                raise TimeoutError("cached unknown motion outcome; no resend")
            return self._receipts[command.command_id]
        if command.job_id in self._jobs:
            raise ValueError("job already consumed a flip; no motion executed")
        self._requests[command.command_id] = command
        self._jobs.add(command.job_id)
        self.execution_count += 1
        self.acknowledgements.append(MotionReceipt(command.job_id, command.command_id, "ACK", False))
        if self.timeout or command.timeout_s < .3:
            self._failed.add(command.command_id)
            raise TimeoutError("simulated deadline exceeded; completion/retreat UNKNOWN")
        mark = self.source.flip_and_retreat(command)
        receipt = MotionReceipt(command.job_id, command.command_id, "COMPLETED", True,
                                mark.captured_at_s, mark, "simulated release and retreat")
        # Corrupt only the reply, AFTER actually selecting the front placed segment.
        # Therefore a bad reply cannot be made safe merely by correct-looking pixels.
        faults = {
            "wrong_job": dict(job_id="unrelated-job"),
            "wrong_command": dict(command_id="unrelated-command"),
            "ack_only": dict(status="ACK", parked=False, completed_at_s=None, retreat=None),
            "not_parked": dict(parked=False),
            "no_watermark": dict(retreat=None),
            "wrong_source": dict(retreat=replace(mark, source_id="unrelated-source")),
            "old_watermark": dict(retreat=command.observed),
        }
        if self.receipt_fault:
            receipt = replace(receipt, **faults[self.receipt_fault])
        self._receipts[command.command_id] = receipt
        return receipt
