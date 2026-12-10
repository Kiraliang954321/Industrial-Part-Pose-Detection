import json

import pytest


def test_summary_counts_visual_hold_and_wrong_accept_separately(tmp_path):
    from yolo_conveyor.multi_arm_cell.recording import finish_run

    episodes = [{
        "seed": 42, "sim_time_s": 100., "events": [],
        "jobs": [
            {"input_face": "front", "outcome": "COMPLETE", "sim_time_s": 75.,
             "physical": {"assembled": True, "collected": True, "pose_errors": []}},
            {"input_face": "back", "outcome": "COMPLETE", "sim_time_s": 24.,
             "physical": {"assembled": False, "collected": False, "pose_errors": []}},
            {"input_face": "side", "outcome": "HOLD", "sim_time_s": 1., "reason": "unknown",
             "physical": {}},
        ],
    }]
    stats = finish_run(tmp_path, "vision", episodes)
    assert stats["physical_success"] == 1
    assert stats["scheduled_jobs"] == 3
    assert stats["unconfirmed_completions"] == 1
    assert stats["validated_parts_per_sim_min"] == pytest.approx(.6)
    assert json.loads((tmp_path / "summary.json").read_text()) == stats
    assert len(json.loads((tmp_path / "evaluator.json").read_text())["episodes"][0]["jobs"]) == 3
