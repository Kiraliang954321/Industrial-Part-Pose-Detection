"""Three-frame decisions, track association and post-pick accounting."""

import math
from dataclasses import asdict, dataclass

import numpy as np

from ..motion import MotionFault
from ..observation import Uncertain
from .correction import grasp_plan
from .perception import Detection
from .recipes import RECIPES


class NoCandidate(Uncertain):
    """The cameras responded, but the remaining stock cannot be picked safely."""


@dataclass(frozen=True)
class Evidence:
    pose: Detection
    frames: tuple[int, ...]
    timestamp: float


def consistent(poses):
    first = poses[0]
    for p in poses[1:]:
        if (first.recipe != p.recipe or first.face != p.face
                or np.linalg.norm(np.subtract(first.xyz, p.xyz)) > .0012
                or first.axis is None or p.axis is None
                or np.dot(first.axis, p.axis) < math.cos(math.radians(8.))):
            return False
        if (first.tooth_phase_rad is None) != (p.tooth_phase_rad is None):
            return False
        if p.tooth_phase_rad is not None:
            if p.recipe not in RECIPES or not RECIPES[p.recipe].teeth:
                return False
            pitch = math.tau / RECIPES[p.recipe].teeth
            delta = math.remainder(p.tooth_phase_rad - first.tooth_phase_rad, pitch)
            if abs(delta) > math.radians(1.5):
                return False
    return True


class Inspection:
    def __init__(self, vision, emit):
        self.source = vision
        self.frame = 0
        self.emit = emit

    def _capture(self, job, zone, sample):
        self.frame += 1
        try:
            detections = sample()
        except Uncertain as exc:
            self.emit("uncertain", job, frame=self.frame, zone=zone, reason=str(exc))
            raise
        self.emit("frame", job, frame=self.frame, zone=zone, detections=[asdict(p) for p in detections])
        return detections

    def priority(self, pose, job):
        return min(pose.clearance or .04, .03), pose.quality

    def select(self, motion, job):
        frames = []
        rounds = []
        for _ in range(3):
            yield from motion.settle(.025, "A_scan")
            rounds.append(self._capture(job, "A", self.source.scan))
            frames.append(self.frame)
        candidates = []
        for pose in rounds[-1]:
            track = [p for group in rounds for p in group if p.track == pose.track and p.pickable]
            if len(track) == 3 and consistent(track):
                candidates.append(pose)
        candidates.sort(key=lambda p: self.priority(p, job), reverse=True)
        for selected in candidates:
            try:
                point, rotation = grasp_plan(motion, selected)
            except MotionFault as exc:
                self.emit("defer", job, track=selected.track, reason=str(exc))
                continue
            self.emit("selected", job, frames=frames, estimate=asdict(selected),
                      tcp=point.tolist(), rotation=rotation.tolist())
            return selected, rounds[-1], point, rotation
        raise NoCandidate("A: no stable, reachable and isolated RGB candidate")

    def rescan(self, job, selected, before):
        after = self._capture(job, "A_after", self.source.scan)
        if any(p.track == selected.track or np.linalg.norm(
                np.subtract(p.xyz[:2], selected.xyz[:2])) < .014 for p in after):
            raise Uncertain("A: selected target still visible")
        remaining = {p.track: p for p in after}
        for previous in before:
            if previous.track == selected.track:
                continue
            current = remaining.get(previous.track)
            if current is None or np.linalg.norm(np.subtract(previous.xyz[:2], current.xyz[:2])) > .002:
                raise Uncertain("A: unexplained neighbour motion or lost association")
        self.emit("rescanned", job, track=selected.track, remaining=sorted(remaining))

    def observe(self, motion, job, zone, *, held=False):
        label = f"{zone}_held" if held else zone
        for retry in range(2):
            def sample(retry=retry):
                if held:
                    return [self.source.held(zone, motion.arm.tcp, job.recipe)]
                return [self.source.inspect(zone, alternate=bool(retry))]

            try:
                frames = []
                poses = []
                for _ in range(3):
                    yield from motion.settle(.025, f"{label}_observe")
                    poses.extend(self._capture(job, label, sample))
                    frames.append(self.frame)
                if not consistent(poses):
                    raise Uncertain(f"{label}: inconsistent estimates")
                evidence = Evidence(poses[-1], tuple(frames), float(motion.arm.data.time))
                self.emit("observation", job, zone=label, frames=frames, estimate=asdict(evidence.pose))
                return evidence
            except Uncertain as exc:
                if retry:
                    raise
                self.emit("reinspect", job, zone=label, reason=str(exc))
                yield from motion.settle(.12, f"{label}_stabilize")
