"""Control contract and rendered MuJoCo fixture checks."""

import numpy as np
import pytest

from yolo_conveyor.coarse_pose.control import Observation, Settings, run_loop, signed_delta_deg
from yolo_conveyor.coarse_pose.station import SETTLE_STEPS, Station
from yolo_conveyor.coarse_pose.vision import StationVision


@pytest.mark.parametrize(("target", "measured", "expected"), [
    (10, 350, 20), (350, 10, -20), (370, -10, 20), (0, 180, -180),
])
def test_signed_delta_wraps(target, measured, expected):
    assert signed_delta_deg(target, measured) == expected


def test_reversed_head_is_not_an_aligned_axis():
    assert 180 % 180 == 0 % 180
    frames = iter((Observation("screw", 180), Observation("screw", 135)))
    commands = []
    result = run_loop(lambda: next(frames), commands.append, Settings(0, max_steps=1))
    assert result.status == "LIMIT"
    assert commands == [-45]
    assert len(result.observations) == 2


@pytest.mark.parametrize("angle", [0, 15, 345])
def test_inclusive_tolerance_requires_no_adjustment(angle):
    commands = []
    result = run_loop(lambda: Observation("screw", angle), commands.append, Settings(0))
    assert result.status == "PASS"
    assert not commands


@pytest.mark.parametrize(("observation", "status", "reason"), [
    (Observation("wrong_part"), "REJECT", "wrong_part"),
    (Observation("empty"), "REJECT", "empty"),
    (Observation(None, reason="occluded"), "UNCERTAIN", "occluded"),
    (Observation("screw"), "UNCERTAIN", "no_directed_angle"),
    (Observation("screw", 0, "bad_geometry"), "UNCERTAIN", "bad_geometry"),
    (Observation("screw", float("nan")), "UNCERTAIN", "no_directed_angle"),
])
def test_rejection_requires_no_adjustment(observation, status, reason):
    commands = []
    result = run_loop(lambda: observation, commands.append, Settings(0))
    assert (result.status, result.reason) == (status, reason)
    assert not commands


def test_persistent_error_hits_adjustment_budget():
    commands = []
    result = run_loop(lambda: Observation("screw", 90), commands.append,
                      Settings(0, max_step_deg=30, max_steps=2))
    assert result.status == "LIMIT"
    assert commands == [-30, -30]
    assert len(result.observations) == 3


@pytest.mark.parametrize(("after", "status"), [
    (Observation("screw", 10), "PASS"),
    (Observation(None, reason="occluded"), "UNCERTAIN"),
])
def test_last_adjustment_still_requires_reinspection(after, status):
    frames = iter((Observation("screw", 50), after))
    commands = []
    result = run_loop(lambda: next(frames), commands.append, Settings(0, max_steps=1))
    assert result.status == status
    assert commands == [-45]
    assert result.observations[-1] == after


@pytest.fixture(scope="module")
def rendered_station():
    station = Station()
    try:
        station.reset("empty", None)
        yield station, StationVision(station.render())
    finally:
        station.close()


@pytest.mark.parametrize(("kind", "initial", "occluded", "status", "adjustments"), [
    ("screw", 180, False, "PASS", 4),
    ("wrong_part", None, False, "REJECT", 0),
    ("empty", None, False, "REJECT", 0),
    ("screw", 108, True, "UNCERTAIN", 0),
])
def test_rendered_fixture_reobserves_after_physical_commands(
    rendered_station, kind, initial, occluded, status, adjustments,
):
    station, vision = rendered_station
    station.reset(kind, initial, occluded=occluded)
    frames = []

    def observe():
        frames.append(station.render())
        return vision.observe(frames[-1])

    result = run_loop(observe, station.move, Settings(0))
    assert result.status == status
    assert len(result.commands_deg) == adjustments
    assert len(frames) == adjustments + 1
    assert station.data.time / station.model.opt.timestep == pytest.approx(adjustments * SETTLE_STEPS)
    if status == "PASS":
        assert abs(signed_delta_deg(0, result.observations[0].angle_deg)) >= 170
        assert abs(signed_delta_deg(0, station.joint_deg_for_scoring())) <= 15
        assert not np.array_equal(frames[0], frames[-1])
