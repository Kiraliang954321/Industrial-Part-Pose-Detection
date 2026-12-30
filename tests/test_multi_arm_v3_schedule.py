"""Dispatch boundary tests. Only lease and encoder fixtures, no simulated pickup."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.motion import MotionFault
from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.ownership import TransferFault
from yolo_conveyor.multi_arm_cell.v2.actions import Actions
from yolo_conveyor.multi_arm_cell.v2.perception import Detection
from yolo_conveyor.multi_arm_cell.v2.pipeline import Pipeline
from yolo_conveyor.multi_arm_cell.v2.recipes import BEARING, GEAR
from yolo_conveyor.multi_arm_cell.v2.scene import Cell, batch
from yolo_conveyor.multi_arm_cell.v3.schedule import ScheduleMixin


class Dispatch(ScheduleMixin, Pipeline):
    now = 1.


@pytest.fixture(scope="module")
def cell():
    assets = Path("data/robot-assets/panda-a662de6")
    if not (assets / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets")
    with Cell(assets, batch(2, "mixed", 912), 912) as world:
        yield world


@pytest.fixture
def flow(cell):
    f = Dispatch(cell, None, 2, lambda event: None)
    first, second = f.jobs
    first.state, second.state = "R3_PICK", "I_READY"
    for zone, job in (("B", first), ("I", second)):
        slot = f.slots[zone]
        job.token, job.recipe = f"track-{job.name}", BEARING
        slot.book(slot.sender, job.name, job.token, job.recipe.revision)
        slot.ready(job.name, supported=True, clear=True, now=.3)
    f.current["R3"] = first
    assert f.resources.acquire("R3", ("B", "X23"))
    f.scheduler.routines["R3"] = iter(())
    return f


def claim(slot):
    identity = slot.lease.job, slot.token, slot.revision
    ticket = slot.authorize(*identity, (1, 2, 3), .8, 1.)
    slot.consume(ticket, slot.receiver, *identity, 1.)


def test_lookahead_requires_consumption_and_preserves_serial_mode(flow):
    scheduler = flow.scheduler
    scheduler._dispatch()
    assert "R2" not in flow.current
    claim(flow.slots["B"])
    scheduler.parallel = False
    scheduler._dispatch()
    assert "R2" not in flow.current
    scheduler.parallel = True
    flow.resources.release("R3", ("X23",))
    with pytest.raises(TransferFault, match="ownership"):
        scheduler._dispatch()
    assert "R2" not in flow.current


@pytest.mark.parametrize("timeout", [False, True])
def test_early_inspection_cannot_overwrite_a_held_lease(flow, monkeypatch, timeout):
    first, second = flow.jobs
    b = flow.slots["B"]
    claim(b)
    flow.scheduler._dispatch()
    assert flow.current["R2"] is second
    assert set(flow.resources.owned("R2")) == {"I", "X12", "C", "Q2"}
    claim(flow.slots["I"])
    flow._book(second, "B")
    assert b.lease.job == first.name and b.epoch == 1
    with pytest.raises(TransferFault):
        flow._book(second, "B")
    motion = flow.arms["R2"]
    monkeypatch.setattr(motion.arm, "gripping", lambda: True)
    motion.watch = lambda: False
    waiting = flow._exit(second, "I", motion, "C")
    segment = next(waiting)
    assert segment.name == "C_stabilize" and segment.guard is motion.watch
    if timeout:
        flow.now += 4.1
        with pytest.raises(MotionFault, match="timeout"):
            next(waiting)
        assert b.lease.job == first.name and b.state == "CLAIMED"
        return
    b.vacate(first.name, held=True, clear=True)
    assert next(waiting).name == "C_stabilize"  # Crossing remains locked.
    flow.resources.release("R3", ("B", "X23"))
    assert next(waiting, None) is None
    assert b.lease.job == second.name and b.epoch == 2 and b.state == "RESERVED"
    assert flow.resources.holders["X23"] == "R2"


def test_early_pick_keeps_the_inspection_slot_owned_by_r2(flow):
    slot = flow.slots["I"]
    claim(flow.slots["B"])
    flow.scheduler._dispatch()
    claim(slot)
    job = flow.current["R2"]
    job.state = "R2_PICK"
    next_job = type(job)("J03")
    flow.jobs.append(next_job)
    flow.scheduler._dispatch()
    assert "R1" not in flow.current
    flow.direct_transfer = True
    flow.scheduler._dispatch()
    assert flow.current["R1"] is next_job
    assert flow.resources.owned("R1") == ["A"]
    flow._book(next_job, "I")
    assert slot.lease.job == job.name and slot.state == "CLAIMED"
    assert flow.resources.holders["X12"] == "R2"


def test_indexing_retains_crossing_through_c_reinspection(flow, monkeypatch):
    claim(flow.slots["B"])
    flow.scheduler._dispatch()
    claim(flow.slots["I"])
    job = flow.current["R2"]
    motion = flow.arms["R2"]
    monkeypatch.setattr(motion.arm, "gripping", lambda: True)
    assert list(flow._exit(job, "I", motion, "C")) == []
    assert flow.resources.holders["X12"] == "R2"

    def inspect(*_):
        yield "C_observe"
        return "confirmed"

    monkeypatch.setattr(Pipeline, "_at_c", inspect)
    routine = flow._at_c(job, None)
    assert next(routine) == "C_observe" and flow.resources.holders["X12"] == "R2"
    assert next(routine, None) is None
    assert "X12" not in flow.resources.holders


def test_candidate_order_is_optical_and_identical_for_both_modes(cell, monkeypatch):
    front = Detection("bearing", "front", (0., 0., 0.), (), .96, .98, (0., 0., 1.),
                      clearance=.012)
    back = replace(front, face="back", recipe="gear", clearance=.026)
    for parallel in (True, False):
        flow = Dispatch(cell, None, 2, lambda event: None, parallel=parallel)
        priority = flow.inspection.priority
        first, second = flow.jobs
        assert priority(front, first) > priority(back, first)
        assert priority(front, second) < priority(back, second)
    monkeypatch.setattr(cell, "baseline", True, raising=False)
    original = Dispatch(cell, None, 2, lambda event: None)
    for job in original.jobs:
        assert original.inspection.priority(back, job) > original.inspection.priority(front, job)


def test_empty_wrist_cruise_keeps_speed_limit_and_guarded_insert_path(flow):
    motion = flow.arms["R2"]
    goal = motion.arm.joints.copy()
    goal[6] -= 2.4
    before = Actions(motion.arm)
    short = motion._path([goal], "C_approach")
    assert len(short.targets) < len(before._path([goal], "C_approach").targets)
    assert np.max(abs(np.diff(short.targets[:, :7], axis=0))) <= 1.55 * motion.dt + 1e-12
    np.testing.assert_allclose(short.targets[-1, :7], goal)
    motion = flow.arms["R3"]
    before = Actions(motion.arm)
    target = motion.arm.joints + .005
    for stage in ("D1_insert", "D2_tare", "D3_preinsert"):
        np.testing.assert_array_equal(motion._path([target], stage).targets,
                                      before._path([target], stage).targets)


def test_transfer_index_must_be_confirmed_before_publication(flow, monkeypatch):
    job = flow.jobs[1]
    job.state, job.recipe = "TRANSFER", GEAR
    pose = Detection("gear", "front", (0., 0., 0.), (), .98, .99, (0., 0., 1.),
                     tooth_phase_rad=.11)
    reached = []

    def place(station, recipe, zone, rotation):
        assert zone == "B" and recipe is GEAR
        yield "rotate_and_lower"

    def observe(motion, checked, zone):
        assert checked is job and zone == "B"
        yield "new_frames"
        return SimpleNamespace(pose=pose)

    monkeypatch.setattr(flow.arms["R2"], "place", place)
    monkeypatch.setattr(flow.cell, "supported", lambda zone: True)
    monkeypatch.setattr(flow.inspection, "observe", observe)
    monkeypatch.setattr(flow, "_ready", lambda job, zone: reached.append(zone))
    routine = flow._index_and_place(job, pose)
    assert next(routine) == "rotate_and_lower"
    assert next(routine) == "new_frames"
    with pytest.raises(Uncertain, match="indexing unconfirmed"):
        next(routine)
    assert not reached
