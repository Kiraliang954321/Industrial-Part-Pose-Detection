from pathlib import Path

import pytest

ASSETS = Path("data/robot-assets/panda-a662de6")


def test_buffer_requires_evidence_expiry_and_exclusive_physical_exit():
    from yolo_conveyor.multi_arm_cell.ownership import Buffer, TransferFault

    slot = Buffer("I", "R1", "R2")
    lease = slot.reserve("R1", "job-001")
    with pytest.raises(TransferFault):
        slot.reserve("R1", "job-002")
    with pytest.raises(TransferFault):
        slot.placed(lease, supported=True, clear=False, now=3.0)
    slot.placed(lease, supported=True, clear=True, now=3.0)
    with pytest.raises(TransferFault):
        slot.issue(lease, (1, 2, 3), observed_at=2.9, now=3.1)
    permit = slot.issue(lease, (4, 5, 6), observed_at=3.15, now=3.15)
    with pytest.raises(TransferFault):
        slot.claim(permit, "R2", now=30.0)
    permit = slot.issue(lease, (7, 8, 9), observed_at=30.1, now=30.1)
    with pytest.raises(TransferFault):
        slot.claim(permit, "R3", now=30.2)
    slot.claim(permit, "R2", now=30.2)
    with pytest.raises(TransferFault):
        slot.claim(permit, "R2", now=30.3)
    with pytest.raises(TransferFault):
        slot.picked(lease, held=True, clear=False)
    slot.picked(lease, held=True, clear=True)
    assert slot.reserve("R1", "job-002").epoch == lease.epoch + 1


def test_reference_three_arms_complete_one_physical_bearing():
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.reference import Reference
    from yolo_conveyor.multi_arm_cell.scene import Cell

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets before running physical tests")
    with Cell(ASSETS) as cell:
        cell.reset(seed=42)
        flow = Coordinator(cell, Reference(cell))
        result = flow.run()
        assert result[0]["outcome"] == "COMPLETE", result
        assert result[0]["physical"]["assembled"]
        assert result[0]["physical"]["released"]
        assert result[0]["physical"]["collected"]
        assert [e["owner"] for e in flow.events if e["event"] == "ownership"] == [
            "A", "R1", "I", "R2", "B", "R3", "D", "R3", "OUT"
        ]
        assert not result[0]["assisted_grasp"]
        assert cell.collision() is None
