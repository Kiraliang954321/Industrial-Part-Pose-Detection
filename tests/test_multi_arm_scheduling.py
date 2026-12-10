from pathlib import Path

import pytest


def test_separated_approach_uses_shared_clock_and_requests_no_zone():
    from yolo_conveyor.multi_arm_cell.coordinator import Coordinator
    from yolo_conveyor.multi_arm_cell.perception import Vision
    from yolo_conveyor.multi_arm_cell.scene import Cell

    assets = Path("data/robot-assets/panda-a662de6")
    if not (assets / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets before running physical tests")
    with Cell(assets, faces=("front", "back", "front")) as cell:
        cell.reset(seed=42)
        flow = Coordinator(cell, Vision(cell.capture, cell.calibration), overlap=True)
        results = flow.run()
        assert [r["outcome"] for r in results] == ["COMPLETE"] * 3, results
        assert all(r["physical"]["assembled"] and r["physical"]["collected"] for r in results)
        assert sum(event["event"] == "parallel_motion" for event in flow.events) >= 2
        assert sum(event["event"] == "turnover" for event in flow.events) == 1
        assert all(slot.state == "EMPTY" for slot in flow.slots.values())
        assert not cell.supported("D")
        assert cell.data.time > 100
