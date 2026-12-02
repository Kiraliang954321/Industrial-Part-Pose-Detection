"""Hardware-neutral, bounded synchronous ports. No serial/PWM implementation."""

from dataclasses import asdict, dataclass, field
import hashlib
import math
import re
from typing import Literal, Protocol, Sequence

import numpy as np


def valid_id(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) is not None


@dataclass(frozen=True)
class SourceStamp:
    """Acquisition identity, NOT inference/arrival time. One clock domain per source."""

    source_id: str
    frame_number: int
    captured_at_s: float

    def __post_init__(self):
        if (not valid_id(self.source_id) or type(self.frame_number) is not int or
                self.frame_number < 0 or not math.isfinite(self.captured_at_s) or self.captured_at_s < 0):
            raise ValueError("invalid source identity/time")


@dataclass(frozen=True)
class FramePacket:
    stamp: SourceStamp
    bgr: np.ndarray = field(repr=False, compare=False)
    video_file: str
    video_sha256: str
    decoded_frame_index: int
    media_time_s: float

    def record(self):
        return dict(source=asdict(self.stamp), video_file=self.video_file,
                    video_sha256=self.video_sha256, decoded_frame_index=self.decoded_frame_index,
                    media_time_s=self.media_time_s,
                    decoded_pixel_sha256=hashlib.sha256(self.bgr.tobytes()).hexdigest())


@dataclass(frozen=True)
class FlipCommand:
    job_id: str
    command_id: str
    observed: SourceStamp
    timeout_s: float
    action: Literal["flip"] = field(default="flip", init=False)
    recipe: Literal["bearing"] = field(default="bearing", init=False)

    def __post_init__(self):
        if not valid_id(self.job_id) or not valid_id(self.command_id):
            raise ValueError("invalid job/command ID")
        if not math.isfinite(self.timeout_s) or not 0 < self.timeout_s <= 60:
            raise ValueError("timeout must be finite and in (0, 60]")


@dataclass(frozen=True)
class MotionReceipt:
    job_id: str
    command_id: str
    status: Literal["ACK", "COMPLETED", "FAULT"]
    parked: bool
    completed_at_s: float | None = None
    retreat: SourceStamp | None = None
    detail: str = ""


class ArmAdapter(Protocol):
    def execute(self, command: FlipCommand) -> MotionReceipt:
        """Submit ONCE and await final completion/retreat within command.timeout_s.

        ACK is only transport progress. Return COMPLETED + parked + an acquisition
        watermark, or raise TimeoutError/OSError on unknown outcome. Never retry
        motion internally. Deduplicate IDs including after timeout; conflicting IDs
        must fail without executing. A real implementation must bound ALL its I/O.
        """
        ...


class FrameSource(Protocol):
    def acquire(self, count: int, *, timeout_s: float) -> Sequence[FramePacket]:
        """Return up to count packets or raise within timeout_s; preserve source IDs.

        After retreat the caller checks BOTH sequence and capture time against the
        receipt watermark. Do not re-number old buffered frames to make them fresh.
        """
        ...


class AppearanceReader(Protocol):
    def observe(self, images: Sequence[np.ndarray]) -> list[dict]:
        """Pixels only: no job ID, scenario, motion receipt, or expected outcome."""
        ...
