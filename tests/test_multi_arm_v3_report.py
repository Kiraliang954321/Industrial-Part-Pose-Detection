"""Protocol invariants independent of the offscreen renderer."""

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v3.cli import options
from yolo_conveyor.multi_arm_cell.v3.report import compare, score
from yolo_conveyor.multi_arm_cell.v3.scene import stock
from yolo_conveyor.multi_arm_cell.v3.suite import cases, check, freeze


def test_all_registered_pairs_share_the_same_manifest_and_render_policy(tmp_path):
    root = tmp_path / "plan"
    assert freeze(root) == check(root)
    plan = dict(cases())
    assert len(plan) == 63
    for flags in plan.values():
        options(flags)
    for seed in (9301, 9302):
        a, b = [options(plan[f"complex-{seed}-{m}"]) for m in ("serial", "parallel")]
        assert not a.parallel and b.parallel
        assert stock(a) == stock(b) and a.stills == b.stills
        assert len(stock(a)) == a.count + 1 and stock(a)[-1].recipe == "unknown"
    (root / "plan.sha256").write_text("changed", encoding="ascii")
    with pytest.raises(ValueError, match="plan changed"):
        check(root)


def test_mismatched_world_must_not_generate_a_speedup():
    rows = {f"complex-1-{p}": {"parallel": p, "seed": 1, "world": str(p)}
            for p in (False, True)}
    with pytest.raises(ValueError, match="unmatched pair"):
        compare(rows)


def test_missed_back_face_and_unprocessed_job_remain_in_denominators():
    rows = [{"jobs": [{"physical_success": False, "physical": {}}],
             "stock": [{"recipe": "gear", "actual": "back", "observed": None,
                        "prediction": None, "handoff": False}],
             "validated": 0, "sim_s": 10., "triple_fraction": 0.}]
    result = score(rows)
    for ratio in (result["recognition"]["gear"], result["face"], result["corrected"],
                  result["assembled"], result["completed"]):
        assert (ratio["x"], ratio["n"]) == (0, 1)
    assert result["cycle_s"] is None and result["validated_per_sim_min"] == 0
