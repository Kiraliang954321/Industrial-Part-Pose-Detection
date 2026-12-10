from pathlib import Path

import numpy as np
import pytest

ASSETS = Path("data/robot-assets/panda-a662de6")


@pytest.fixture
def cell_context():
    from yolo_conveyor.multi_arm_cell.scene import Cell

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets before running physical tests")
    return Cell


def test_empty_grasp_does_not_lift_or_transfer(cell_context):
    from yolo_conveyor.multi_arm_cell.config import HEIGHT, STATIONS
    from yolo_conveyor.multi_arm_cell.handling import pick
    from yolo_conveyor.multi_arm_cell.motion import Motion, MotionFault

    with cell_context(ASSETS, faces=()) as cell:
        events = []
        motion = Motion(cell.arms["R1"], lambda arm, stage: events.append(stage))
        target = STATIONS["A"]
        with pytest.raises(MotionFault, match="empty or asymmetric"):
            pick(motion, [*target.xy, target.z + HEIGHT / 2], zone="A")
        assert "A_lift" not in events
        assert not cell.arms["R1"].gripping()
        assert cell.collision() is None


def test_raised_part_forced_free_stops_without_handoff(cell_context):
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.reference import Reference

    with cell_context(ASSETS, faces=("front",)) as cell:
        cell.reset(42)
        injected_at = None

        def disturb(flow, arm, stage):
            nonlocal injected_at
            if stage == "A_lift" and cell.arms[arm].tcp[2] > .835 and injected_at is None:
                injected_at = flow.now
            if injected_at is not None:
                active = flow.now - injected_at < .009
                cell.data.xfrc_applied[cell.parts[0], 1] = -12. if active else 0.

        flow = Coordinator(cell, Reference(cell), tick=disturb)
        result = flow.run()[0]
        assert injected_at is not None
        assert result["outcome"] == "HOLD"
        assert flow.events[-1]["held_by"] == []
        assert not any(event["event"] == "permit" for event in flow.events)
        assert np.linalg.norm(cell.data.xpos[cell.parts[0]] - cell.arms["R1"].tcp) > .035


def test_side_standing_piece_does_not_leave_supply(cell_context):
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.perception import Vision

    with cell_context(ASSETS, faces=("side",)) as cell:
        cell.reset(42)
        flow = Coordinator(cell, Vision(cell.capture, cell.calibration))
        result = flow.run()[0]
        assert result["outcome"] == "HOLD"
        assert sum(event["event"] == "observation_rejected" for event in flow.events) == 2
        assert not any(event["event"] == "permit" for event in flow.events)
        assert flow.owner == "A"


def test_black_inspection_remains_rejected_with_gt_available_to_evaluator(cell_context, monkeypatch):
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.perception import Vision
    from yolo_conveyor.multi_arm_cell.reference import Reference

    def forbidden(*args, **kwargs):
        pytest.fail("vision attempted to use the GT reference adapter")

    monkeypatch.setattr(Reference, "sample", forbidden)
    with cell_context(ASSETS, faces=("front",)) as cell:
        def capture(name):
            image = cell.capture(name)
            return np.zeros_like(image) if name == "I" else image

        cell.reset(42)
        flow = Coordinator(cell, Vision(capture, cell.calibration))
        result = flow.run()[0]
        assert result["outcome"] == "HOLD"
        assert "blank" in result["reason"]
        assert flow.owner == "I"
        assert flow.slots["I"].state == "READY"
        assert not any(event["event"] == "claimed" for event in flow.events)


def test_offset_spindle_causes_measured_stop_and_loaded_withdrawal(cell_context):
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.reference import Reference

    with cell_context(ASSETS, shaft_offset=.006) as cell:
        cell.reset(42)
        flow = Coordinator(cell, Reference(cell))
        result = flow.run()[0]
        assert result["outcome"] == "HOLD"
        assert "wrist feedback stop" in result["reason"]
        assert any(event.get("stage") == "D_retreat_held" for event in flow.events)
        assert flow.events[-1]["held_by"] == ["R3"]
        assert cell.arms["R3"].gripping()
        assert not result["physical"].get("assembled", False)
