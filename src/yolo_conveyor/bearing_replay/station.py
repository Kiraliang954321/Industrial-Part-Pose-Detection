"""Single-job inspect/one-flip/recheck policy. No fixture or simulator imports."""

from dataclasses import asdict, dataclass, field
import math

from .contracts import (AppearanceReader, ArmAdapter, FlipCommand, FramePacket,
                        FrameSource, MotionReceipt, SourceStamp, valid_id)


@dataclass
class InspectionWindow:
    phase: str
    packets: tuple[FramePacket, ...]
    readings: list[dict]
    reason: str
    face: str | None
    fresh: bool

    def record(self):
        return dict(phase=self.phase, reason=self.reason, face=self.face, fresh=self.fresh,
                    eligible=self.reason == "ok",
                    frames=[dict(**packet.record(), reading=reading)
                            for packet, reading in zip(self.packets, self.readings)])


@dataclass
class JobResult:
    job_id: str
    event_id: str
    decision: str = "HOLD"
    reason: str = "not_finished"
    motion_locked: bool = False
    latched: bool = False
    windows: list[InspectionWindow] = field(default_factory=list)
    commands: list[FlipCommand] = field(default_factory=list)
    receipts: list[MotionReceipt] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    error: str | None = None

    def record(self):
        # A rejected/stale packet is never promoted to an "after" or final view.
        final = next((w for w in reversed(self.windows) if w.fresh and w.reason == "ok"), None)
        if self.commands and (final is None or final.phase != "recheck"):
            final = None
        return dict(job_id=self.job_id, event_id=self.event_id, decision=self.decision,
                    reason=self.reason, latched=self.latched, motion_locked=self.motion_locked,
                    action_count=len(self.commands), commands=[asdict(c) for c in self.commands],
                    receipts=[asdict(r) for r in self.receipts], states=self.states, error=self.error,
                    observations=[w.record() for w in self.windows],
                    final_view=(dict(phase=final.phase, face=final.face,
                                     source_frames=[asdict(p.stamp) for p in final.packets]) if final else None))


def freshness(packets: tuple[FramePacket, ...], after: SourceStamp | None) -> str:
    if len(packets) != 3:
        return "insufficient_source_frames"
    source_id = after.source_id if after else packets[0].stamp.source_id
    previous = after
    for packet in packets:
        stamp = packet.stamp
        if stamp.source_id != source_id:
            return "source_identity_changed"
        if previous and stamp.frame_number <= previous.frame_number:
            return "stale_source_frame"
        if previous and stamp.captured_at_s <= previous.captured_at_s:
            return "stale_capture_time"
        previous = stamp
    return "ok"


def receipt_problem(receipt: MotionReceipt, command: FlipCommand) -> str | None:
    if receipt.job_id != command.job_id or receipt.command_id != command.command_id:
        return "receipt_identity_mismatch"
    if receipt.status != "COMPLETED" or receipt.parked is not True:
        return "receipt_not_completed_parked"
    mark, completed, observed = receipt.retreat, receipt.completed_at_s, command.observed
    if mark is None or completed is None:
        return "receipt_missing_retreat"
    if mark.source_id != observed.source_id:
        return "receipt_source_mismatch"
    if (not math.isfinite(completed) or not observed.captured_at_s < completed <= mark.captured_at_s or
            mark.frame_number < observed.frame_number or
            mark.captured_at_s > observed.captured_at_s + command.timeout_s):
        return "receipt_invalid_retreat"
    return None


class BearingStation:
    """One synchronous caller; every terminal job ID is latched, including failures.

    Re-entering run() with the same job ID returns its existing result without
    acquiring frames or re-sending motion. No retry/rearm API is provided.
    """

    def __init__(self, reader: AppearanceReader, *, motion_timeout_s: float = 1,
                 capture_timeout_s: float = 1):
        if any(not math.isfinite(t) or not 0 < t <= 60
               for t in (motion_timeout_s, capture_timeout_s)):
            raise ValueError("timeouts must be finite and in (0, 60]")
        self.reader = reader
        self.motion_timeout_s, self.capture_timeout_s = motion_timeout_s, capture_timeout_s
        self.results: dict[str, JobResult] = {}

    def _inspect(self, phase: str, source: FrameSource, after: SourceStamp | None = None):
        packets = tuple(source.acquire(3, timeout_s=self.capture_timeout_s))
        fresh_reason = freshness(packets, after)
        # Diagnostic inference also shows why visually front STALE packets cannot pass.
        # Only the pixels reach the reader, never any packet/scenario/motion metadata.
        readings = self.reader.observe([packet.bgr for packet in packets])
        if len(readings) != len(packets):
            raise ValueError("appearance reader returned an incomplete batch")
        reason = fresh_reason
        face = None
        if reason == "ok":
            reason = next((r["reason"] for r in readings if r["reason"] != "ok"), "ok")
            if reason == "ok":
                faces = {r.get("face") for r in readings}
                if len(faces) != 1 or not faces <= {"front", "back"}:
                    reason = "inconsistent_face"
                elif any(math.dist(readings[0]["center_px"], r["center_px"]) > 3 for r in readings):
                    reason = "unstable_center"
                else:
                    face = readings[0]["face"]
        return InspectionWindow(phase, packets, readings, reason, face, fresh_reason == "ok")

    @staticmethod
    def _finish(result: JobResult, reason: str, *, passed=False, locked=False):
        result.decision, result.reason = ("PASS" if passed else "HOLD"), reason
        result.motion_locked, result.latched = locked, True
        result.states.append(result.decision)
        return result

    def run(self, job_id: str, source: FrameSource, arm: ArmAdapter) -> JobResult:
        # Leave room for the deterministic per-job command suffix inside the ID contract.
        if not valid_id(job_id) or len(job_id) > 80:
            raise ValueError("job ID must be 1..80 safe ASCII characters")
        if job_id in self.results:
            return self.results[job_id]
        result = JobResult(job_id, f"{job_id}-event", states=["INSPECT"])
        self.results[job_id] = result
        try:
            initial = self._inspect("inspect", source)
            result.windows.append(initial)
            if initial.reason != "ok":
                return self._finish(result, initial.reason)
            if initial.face == "front":
                return self._finish(result, "front_verified", passed=True)
            command = FlipCommand(job_id, f"{job_id}-flip-01", initial.packets[-1].stamp,
                                  self.motion_timeout_s)
            # Record consumption BEFORE calling the adapter: exception/timeout is not retryable.
            result.commands.append(command)
            result.states.extend(["FLIP_REQUESTED", "WAIT_COMPLETION"])
            try:
                receipt = arm.execute(command)
            except TimeoutError as exc:
                result.error = str(exc)
                return self._finish(result, "motion_timeout", locked=True)
            except Exception as exc:
                result.error = f"{type(exc).__name__}: {exc}"
                return self._finish(result, "motion_outcome_unknown", locked=True)
            result.receipts.append(receipt)
            problem = receipt_problem(receipt, command)
            if problem:
                return self._finish(result, problem, locked=True)
            result.states.extend(["PARKED_MATCHED", "RECHECK"])
            recheck = self._inspect("recheck", source, receipt.retreat)
            result.windows.append(recheck)
            if recheck.reason != "ok":
                return self._finish(result, recheck.reason)
            if recheck.face != "front":
                return self._finish(result, "back_after_flip")
            return self._finish(result, "fresh_front_after_flip", passed=True)
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            return self._finish(result, "inspection_error", locked=bool(result.commands))
