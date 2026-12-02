"""Deterministic scene generation / independent expectations; never imported by policy.

FFV1 preserves the probe pixels. Recognition only receives VideoCapture-decoded BGR.
"""

from dataclasses import asdict, dataclass
import hashlib
import math
from pathlib import Path
from typing import Sequence

import cv2

from .contracts import FramePacket, SourceStamp
from .render import draw_bearing


@dataclass(frozen=True)
class Scenario:
    before_face: str
    placed_face: str
    angle: float
    fault: str
    expected_decision: str
    expected_actions: int
    expected_reason: str
    expected_submissions: int
    expected_completion: str
    expected_recheck_fresh: bool | None
    expected_final_face: str | None
    expected_motion_locked: bool = False

    def expectation(self):
        return dict(decision=self.expected_decision, reason=self.expected_reason,
                    requests=self.expected_actions, simulated_submissions=self.expected_submissions,
                    completion_status=self.expected_completion,
                    motion_locked=self.expected_motion_locked,
                    recheck_fresh=self.expected_recheck_fresh,
                    final_view=(dict(phase="inspect" if not self.expected_actions else "recheck",
                                     face=self.expected_final_face) if self.expected_final_face else None))


SCENARIOS = {
    "front": Scenario("front", "front", 73, "", "PASS", 0, "front_verified", 0,
                      "NOT_REQUESTED", None, "front"),
    "flip": Scenario("back", "front", -22, "", "PASS", 1, "fresh_front_after_flip", 1,
                     "COMPLETED_PARKED", True, "front"),
    "stuck": Scenario("back", "back", 47, "", "HOLD", 1, "back_after_flip", 1,
                      "COMPLETED_PARKED", True, "back"),
    "stale": Scenario("back", "front", -22, "stale_packets", "HOLD", 1, "stale_source_frame", 1,
                      "COMPLETED_PARKED", False, None),
    "timeout": Scenario("back", "front", -22, "motion_timeout", "HOLD", 1, "motion_timeout", 1,
                        "UNKNOWN", None, None, True),
}


@dataclass(frozen=True)
class Clip:
    path: Path
    relative_file: str
    sha256: str
    canonical_stamps: tuple[SourceStamp, ...]
    packet_stamps: tuple[SourceStamp, ...]
    pixel_hashes: tuple[str, ...]
    fps: int = 10

    def record(self):
        return dict(file=self.relative_file, sha256=self.sha256, codec="FFV1", fps=self.fps,
                    canonical_source_stamps=[asdict(s) for s in self.canonical_stamps],
                    reported_packet_stamps=[asdict(s) for s in self.packet_stamps],
                    rendered_pixel_sha256=list(self.pixel_hashes))


@dataclass(frozen=True)
class ReplayFixture:
    case: str
    before: Clip
    placed: Clip
    scenario: Scenario

    def record(self):
        return dict(case=self.case, generator=asdict(self.scenario), segments=[self.before.record(),
                                                                             self.placed.record()],
                    seeds=dict(before=[10000, 10001, 10002], placed=[10006, 10007, 10008]),
                    note=("stale_packets injects OLD logical IDs/time onto FRONT decoded pixels; "
                          "it is not evidence of a frozen physical camera"))


def grade_record(fixture: ReplayFixture, record: dict, simulation: dict) -> dict:
    """Independent post-run oracle: a matching HOLD alone is not a matching branch.

    Check the recorded provenance against the fixture, not just self-reported
    fresh/eligible flags. Neither this function nor expectations enter the station.
    """
    scenario = fixture.scenario
    commands, receipts = record["commands"], record["receipts"]
    observations = record["observations"]
    completed = scenario.expected_completion == "COMPLETED_PARKED"
    checks = dict(
        decision=record["decision"] == scenario.expected_decision,
        reason=record["reason"] == scenario.expected_reason,
        latched=record["latched"] is True,
        motion_locked=record["motion_locked"] == scenario.expected_motion_locked,
        requests=record["action_count"] == len(commands) == scenario.expected_actions,
        simulated_submissions=simulation["submission_count"] == scenario.expected_submissions,
        completion_status=simulation["completion_status"] == scenario.expected_completion,
        completed_parked_count=simulation["completed_parked_count"] == int(completed),
        unknown_count=simulation["unknown_count"] == int(scenario.expected_completion == "UNKNOWN"),
        error=(bool(record["error"]) if scenario.expected_motion_locked else record["error"] is None),
    )
    checks["command_evidence"] = all(
        c["job_id"] == record["job_id"] and c["command_id"] == f'{record["job_id"]}-flip-01' and
        c["action"] == "flip" and c["recipe"] == "bearing" and
        c["observed"] == asdict(fixture.before.packet_stamps[-1]) and
        math.isfinite(c["timeout_s"]) and 0 < c["timeout_s"] <= 60 for c in commands)
    acks = simulation["acknowledgements"]
    checks["acknowledgements"] = len(acks) == scenario.expected_submissions == len(commands) and all(
        a["job_id"] == c["job_id"] and a["command_id"] == c["command_id"] and
        a["status"] == "ACK" and a["parked"] is False and a["completed_at_s"] is None and
        a["retreat"] is None for a, c in zip(acks, commands))
    checks["receipt_evidence"] = len(receipts) == int(completed)
    mark = None
    if completed:
        if len(receipts) == len(commands) == 1:
            receipt, command = receipts[0], commands[0]
            mark, observed, at = receipt["retreat"], command["observed"], receipt["completed_at_s"]
            checks["receipt_evidence"] = (
                receipt["job_id"] == command["job_id"] and receipt["command_id"] == command["command_id"] and
                receipt["status"] == "COMPLETED" and receipt["parked"] is True and
                mark is not None and at is not None and math.isfinite(at) and
                mark["source_id"] == observed["source_id"] and
                mark["frame_number"] >= observed["frame_number"] and
                observed["captured_at_s"] < at <= mark["captured_at_s"] <=
                observed["captured_at_s"] + command["timeout_s"])
        else:
            checks["receipt_evidence"] = False

    expected_windows = [("inspect", fixture.before, scenario.before_face, True)]
    if scenario.expected_recheck_fresh is not None:
        expected_windows.append(("recheck", fixture.placed, scenario.placed_face,
                                 scenario.expected_recheck_fresh))
    checks["observation_count"] = len(observations) == len(expected_windows)
    for index, (phase, clip, face, fresh) in enumerate(expected_windows):
        if index >= len(observations):
            checks[f"{phase}_evidence"] = False
            continue
        window = observations[index]
        frames = window["frames"]
        reason = "ok" if fresh else scenario.expected_reason
        checks[f"{phase}_evidence"] = (
            window["phase"] == phase and window["fresh"] == fresh and window["eligible"] == fresh and
            window["reason"] == reason and window["face"] == (face if fresh else None) and
            len(frames) == 3 and all(
                frame["source"] == asdict(clip.packet_stamps[i]) and
                frame["video_file"] == clip.relative_file and frame["video_sha256"] == clip.sha256 and
                frame["decoded_frame_index"] == i and
                math.isclose(frame["media_time_s"], i / clip.fps, abs_tol=1e-6) and
                frame["decoded_pixel_sha256"] == clip.pixel_hashes[i] and
                frame["reading"].get("face") == face and frame["reading"]["reason"] == "ok"
                for i, frame in enumerate(frames)))
        if phase == "recheck":
            previous = mark
            after_retreat = bool(mark) and len(frames) == 3
            for frame in frames:
                stamp = frame["source"]
                after_retreat = after_retreat and previous is not None and (
                    stamp["source_id"] == previous["source_id"] and
                    stamp["frame_number"] > previous["frame_number"] and
                    stamp["captured_at_s"] > previous["captured_at_s"])
                previous = stamp
            checks["recheck_freshness"] = bool(after_retreat) == fresh

    expected_final = scenario.expectation()["final_view"]
    if expected_final is None:
        checks["final_view"] = record["final_view"] is None
    else:
        clip = fixture.before if expected_final["phase"] == "inspect" else fixture.placed
        checks["final_view"] = record["final_view"] == dict(
            **expected_final, source_frames=[asdict(s) for s in clip.packet_stamps])
    states = ["INSPECT"]
    if scenario.expected_actions:
        states.extend(["FLIP_REQUESTED", "WAIT_COMPLETION"])
    if completed:
        states.extend(["PARKED_MATCHED", "RECHECK"])
    checks["states"] = record["states"] == [*states, scenario.expected_decision]
    return dict(matches_expected=all(checks.values()), checks=checks,
                failures=[name for name, passed in checks.items() if not passed])


def _encode(root, name, source_id, face, angle, start, *, stale=False):
    target = root / "fixtures" / name
    if target.exists():
        raise FileExistsError(target)
    stamps = tuple(SourceStamp(source_id, start + i, (start + i) / 10) for i in range(3))
    reported = (tuple(SourceStamp(source_id, i, i / 10) for i in (1, 2, 2)) if stale else stamps)
    images = [draw_bearing(face, angle, 10000 + start + i) for i in range(3)]
    writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"FFV1"), 10, (256, 256))
    try:
        if not writer.isOpened():
            raise RuntimeError("OpenCV FFV1 encoder unavailable; no video was substituted")
        for image in images:
            writer.write(image)
    finally:
        writer.release()
    if not target.is_file() or target.stat().st_size == 0:
        raise OSError("video encoding produced no data")
    return Clip(target, target.relative_to(root).as_posix(), hashlib.sha256(target.read_bytes()).hexdigest(),
                stamps, reported, tuple(hashlib.sha256(image.tobytes()).hexdigest() for image in images))


def generate_fixtures(root: Path, cases: Sequence[str]) -> list[ReplayFixture]:
    (root / "fixtures").mkdir(exist_ok=False)
    fixtures = []
    for name in cases:
        scenario = SCENARIOS[name]
        index = tuple(SCENARIOS).index(name)
        source_id = f"replay-source-{index:03d}"
        before = _encode(root, f"{index:03d}-0.avi", source_id,
                         scenario.before_face, scenario.angle, 0)
        placed = _encode(root, f"{index:03d}-1.avi", source_id,
                         scenario.placed_face, scenario.angle + 1, 6,
                         stale=scenario.fault == "stale_packets")
        fixtures.append(ReplayFixture(name, before, placed, scenario))
    return fixtures


def decode_clip(clip: Clip) -> tuple[FramePacket, ...]:
    if hashlib.sha256(clip.path.read_bytes()).hexdigest() != clip.sha256:
        raise ValueError("source video bytes changed")
    capture = cv2.VideoCapture(str(clip.path))
    packets = []
    try:
        if not capture.isOpened():
            raise RuntimeError(f"cannot decode video: {clip.path}")
        for index, stamp in enumerate(clip.packet_stamps):
            ok, bgr = capture.read()
            if not ok or bgr is None or bgr.shape != (256, 256, 3):
                raise RuntimeError("source video has missing/invalid frames")
            # The source identity is supplied by acquisition, not derived from filenames.
            packets.append(FramePacket(stamp, bgr, clip.relative_file, clip.sha256, index,
                                       float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000))
        if capture.read()[0]:
            raise RuntimeError("source video has unexpected extra frames")
    finally:
        capture.release()
    return tuple(packets)
