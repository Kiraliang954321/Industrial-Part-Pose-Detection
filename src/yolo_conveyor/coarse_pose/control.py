"""RGB observation -> bounded relative commands -> fresh observation."""

from dataclasses import dataclass
import math
from typing import Callable, Literal


def signed_delta_deg(target: float, measured: float) -> float:
    if not (math.isfinite(target) and math.isfinite(measured)):
        raise ValueError("angles must be finite")
    return ((target % 360 - measured % 360) + 180) % 360 - 180


@dataclass(frozen=True)
class Observation:
    label: Literal["screw", "wrong_part", "empty"] | None
    angle_deg: float | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Settings:
    target_deg: float
    tolerance_deg: float = 15.0
    max_step_deg: float = 45.0
    max_steps: int = 4

    def __post_init__(self):
        signed_delta_deg(self.target_deg, 0)
        if not 0 < self.tolerance_deg < 180 or not 0 < self.max_step_deg <= 45:
            raise ValueError("expected 0 < tolerance < 180 and 0 < max step <= 45 degrees")
        if type(self.max_steps) is not int or not 0 <= self.max_steps <= 4:
            raise ValueError("expected zero to four adjustments")


@dataclass(frozen=True)
class LoopResult:
    status: Literal["PASS", "REJECT", "UNCERTAIN", "LIMIT"]
    reason: str
    observations: tuple[Observation, ...]
    commands_deg: tuple[float, ...]


def run_loop(observe: Callable[[], Observation], move: Callable[[float], None],
             settings: Settings) -> LoopResult:
    observations: list[Observation] = []
    commands: list[float] = []
    while True:
        current = observe()
        observations.append(current)
        if current.label in ("wrong_part", "empty"):
            status, reason = "REJECT", current.label
            break
        if (current.label != "screw" or current.reason is not None or
                current.angle_deg is None or not math.isfinite(current.angle_deg)):
            status, reason = "UNCERTAIN", current.reason or "no_directed_angle"
            break
        error = signed_delta_deg(settings.target_deg, current.angle_deg)
        if abs(error) <= settings.tolerance_deg:
            status, reason = "PASS", "within_visual_tolerance"
            break
        if len(commands) >= settings.max_steps:
            status, reason = "LIMIT", "adjustment_budget_exhausted"
            break
        delta = max(-settings.max_step_deg, min(settings.max_step_deg, error))
        move(delta)
        commands.append(delta)
    return LoopResult(status, reason, tuple(observations), tuple(commands))
