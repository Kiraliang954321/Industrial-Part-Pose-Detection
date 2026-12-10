"""Pose evidence exchanged between the camera pipeline and cell controls."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Pose:
    xyz: tuple[float, float, float]
    face: str
    confidence: float
    bbox: tuple[int, int, int, int] | None = None
    axis: tuple[float, float, float] | None = None
    class_id: str = "flanged_bearing"


@dataclass(frozen=True)
class Observation:
    pose: Pose
    frames: tuple[int, ...]
    timestamp: float


class Uncertain(ValueError):
    pass
