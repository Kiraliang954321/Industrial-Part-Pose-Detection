"""Safety and liveness properties at the scheduling boundary."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.ownership import TransferFault
from yolo_conveyor.multi_arm_cell.v2.resources import Resources, Slot
from yolo_conveyor.multi_arm_cell.v2.traffic import Sweep

ASSETS = Path("data/robot-assets/panda-a662de6")


def test_crossing_requests_are_atomic_and_keep_the_original_owner():
    resources = Resources()
    assert resources.acquire("R2", ("B", "I", "X12"))
    assert not resources.acquire("R1", ("A", "X12"))
    assert not resources.acquire("R3", ("OUT", "B"))
    assert "A" not in resources.holders and "OUT" not in resources.holders
    with pytest.raises(TransferFault):
        resources.release("R3", ("B",))
    resources.release("R2", ("I", "X12"))
    assert resources.acquire("R1", ("A", "I", "X12"))
    assert resources.holders["B"] == "R2"


@pytest.mark.parametrize("name,sender,receiver", [("I", "R1", "R2"), ("B", "R2", "R3")])
def test_permit_binds_token_receiver_epoch_fresh_frames_and_recipe(name, sender, receiver):
    slot = Slot(name, sender, receiver)
    metadata = ("J01", "track-5", "gear/1")
    slot.book(sender, *metadata)
    with pytest.raises(TransferFault):
        slot.book(sender, "J02", "track-6", "gear_l/1")
    slot.ready("J01", supported=True, clear=True, now=4.)
    with pytest.raises(TransferFault):
        slot.authorize(*metadata, (7, 8, 9), 3.4, 4.2)
    for frames in ((7, 8, 8), (8, 7, 9), (7, 8)):
        with pytest.raises(TransferFault):
            slot.authorize(*metadata, frames, 4.1, 4.2)
    ticket = slot.authorize(*metadata, (7, 8, 9), 4.1, 4.2)
    with pytest.raises(TransferFault):
        slot.consume(ticket, sender, *metadata, 4.3)
    for wrong in (("J02", "track-5", "gear/1"), ("J01", "track-1", "gear/1"),
                  ("J01", "track-5", "gear/2")):
        with pytest.raises(TransferFault):
            slot.consume(ticket, receiver, *wrong, 4.3)
    with pytest.raises(TransferFault):
        slot.consume(replace(ticket, token="other"), receiver, *metadata, 4.3)
    with pytest.raises(TransferFault):
        slot.consume(ticket, receiver, *metadata, 8.)
    with pytest.raises(TransferFault):
        slot.authorize(*metadata, (7, 8, 9), 8., 8.)
    current = slot.authorize(*metadata, (10, 11, 12), 8., 8.)
    slot.consume(current, receiver, *metadata, 8.1)
    with pytest.raises(TransferFault):
        slot.consume(current, receiver, *metadata, 8.2)
    with pytest.raises(TransferFault):
        slot.vacate("J01", held=True, clear=False)
    assert slot.state == "CLAIMED"
    slot.vacate("J01", held=True, clear=True)
    slot.book(sender, *metadata)
    assert slot.epoch == 2
    with pytest.raises(TransferFault):
        slot.consume(current, receiver, *metadata, 8.3)


def test_swept_bounds_check_the_crossing_between_disjoint_endpoints():
    def box(x, y):
        return Sweep(np.array([[x, y, 0.]]) - .02, np.array([[x, y, 0.]]) + .02)

    first = box(-1, 0).union(box(1, 0))
    second = box(0, -1).union(box(0, 1))
    assert not first.conflicts(box(0, 1))
    assert first.conflicts(second)
    assert not first.conflicts(box(0, .2))


@pytest.fixture(scope="module")
def robots():
    from yolo_conveyor.multi_arm_cell.v2.scene import Cell, batch

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets")
    with Cell(ASSETS, batch(1, "mixed", 550), 550) as cell:
        yield cell


@pytest.mark.parametrize("zone,first,second", [("I", "R1", "R2"), ("B", "R2", "R3")])
@pytest.mark.parametrize("height", [1.01, 1.075, 1.105])
def test_two_reachable_panda_trajectories_cannot_claim_one_approach(
        robots, zone, first, second, height):
    from yolo_conveyor.multi_arm_cell.v2.actions import Actions
    from yolo_conveyor.multi_arm_cell.v2.recipes import STATIONS
    from yolo_conveyor.multi_arm_cell.v2.traffic import Traffic

    initial = robots.data.qpos.copy()
    traffic = Traffic(robots)
    for arm in (first, second):
        actions = Actions(robots.arms[arm])
        segment = next(actions.move([*STATIONS[zone].xy, height], stage="conflict"))
        sweep = traffic.plan(segment)
        if arm == first:
            assert traffic.blocker(arm, sweep) is None
            traffic.committed[arm] = sweep
        else:
            assert traffic.blocker(arm, sweep) == first
            del traffic.committed[first]
            assert traffic.blocker(arm, sweep) is None
    np.testing.assert_array_equal(initial, robots.data.qpos)
    assert robots.data.time == 0


@pytest.mark.parametrize("arm", ["R1", "R2", "R3"])
def test_unreachable_candidate_is_declined_before_commands(robots, arm):
    from yolo_conveyor.multi_arm_cell.motion import MotionFault
    from yolo_conveyor.multi_arm_cell.v2.actions import Actions
    from yolo_conveyor.multi_arm_cell.v2.correction import grasp_plan
    from yolo_conveyor.multi_arm_cell.v2.perception import Detection

    pose = Detection("bearing", "front", (1.9, 2.2, .806), (2, 2, 10, 10), .95, .95, (0., 0., 1.))
    controls = robots.data.ctrl.copy()
    with pytest.raises(MotionFault, match="no safe reach"):
        grasp_plan(Actions(robots.arms[arm]), pose)
    np.testing.assert_array_equal(controls, robots.data.ctrl)


def test_viewer_transport_stops_without_a_resume_or_seed_change_during_work():
    import glfw

    from yolo_conveyor.multi_arm_cell.motion import MotionFault
    from yolo_conveyor.multi_arm_cell.v2.viewer import Controls

    c = Controls(37, 1.)
    assert not c.advance()
    c.key(glfw.KEY_N)
    assert c.advance() and not c.advance()
    c.key(glfw.KEY_SPACE)
    c.key(glfw.KEY_RIGHT_BRACKET)
    c.key(glfw.KEY_RIGHT)
    c.key(glfw.KEY_R)
    assert c.advance() and c.speed == 2 and c.seed == 37 and not c.restart
    c.key(glfw.KEY_SPACE)
    assert not c.advance()
    c.key(glfw.KEY_RIGHT)
    assert c.seed == 38
    c.key(glfw.KEY_X)
    c.key(glfw.KEY_SPACE)
    with pytest.raises(MotionFault, match="operator stop"):
        c.advance()
    c.finished = True
    c.key(glfw.KEY_R)
    assert c.restart


def test_three_live_actuator_streams_share_exactly_one_integration_clock():
    from yolo_conveyor.multi_arm_cell.v2.actions import Actions
    from yolo_conveyor.multi_arm_cell.v2.clock import Clock
    from yolo_conveyor.multi_arm_cell.v2.scene import Cell, batch
    from yolo_conveyor.multi_arm_cell.v2.traffic import Traffic

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets")
    with Cell(ASSETS, batch(2, "mixed", 559), 559) as cell:
        traffic = Traffic(cell)
        clock = Clock(cell, lambda *args, **kwargs: None)
        initial = {name: robot.tcp for name, robot in cell.arms.items()}
        streams = []
        for name, robot in cell.arms.items():
            position = initial[name] - [0., 0., .06]
            segment = next(Actions(robot).move(position, stage="lower", duration=.65))
            sweep = traffic.plan(segment)
            assert traffic.blocker(name, sweep) is None
            traffic.committed[name] = sweep
            streams.append(segment)
        for _ in range(650):
            clock.step(streams)
        assert cell.data.time == pytest.approx(.65)
        for segment in streams:
            assert segment.cursor == 650
            assert initial[segment.arm.name][2] - segment.arm.tcp[2] > .04
