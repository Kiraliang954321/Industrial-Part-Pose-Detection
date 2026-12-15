"""Independent checks on the declared sample denominators and the evidence reader."""

import csv
from collections import Counter

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v2.audit import audit_activity, audit_resources
from yolo_conveyor.multi_arm_cell.v2.cli import options
from yolo_conveyor.multi_arm_cell.v2.report import throughput
from yolo_conveyor.multi_arm_cell.v2.suite import trials


def test_registered_groups_are_complete_balanced_and_paired():
    plan = trials()
    assert len(plan) == len({t["name"] for t in plan})
    normal = [options(c["args"]) for c in plan if c["group"] == "normal"]
    families = Counter((a.recipe.split("_")[0], a.face) for a in normal)
    assert len(families) == 4 and min(families.values()) >= 5
    assert len([t for t in plan if t["group"] == "edge"]) >= 6
    paired = {p: {c["seed"] for c in plan if c["group"] == p} for p in ("parallel", "serial")}
    assert paired["serial"] == paired["parallel"] and len(paired["parallel"]) >= 3
    assert not paired["serial"].intersection(a.seed for a in normal)
    for c in plan:
        if c["group"] in ("parallel", "serial"):
            args = options(c["args"])
            assert args.scenario == "complex" and args.count == 8 and not args.record
            assert args.parallel == (c["group"] == "parallel")


def test_motion_ledger_rejects_spurious_concurrency(tmp_path):
    path = tmp_path / "motion.csv"
    activity = {"sample_period_s": .02, "longest_triple_s": 1.}
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("sim_s", "arm", "job", "stage", "body", "loaded", "effective",
                         "joint_delta_rad", "tcp_delta_mm"))
        for i in range(51):
            for arm in (1, 2, 3):
                writer.writerow((round(.02 * i, 3), f"R{arm}", f"J{arm}", "transfer",
                                 arm, 1, 1, .001, .2))
    assert audit_activity(path, activity)["end_s"] == 1.
    source = path.read_text()
    for corrupt in (source.replace("J1", "J2"), source.replace("transfer,1,1,1", "transfer,1,0,1"),
                    source.replace(",0.001,0.2", ",0,0")):
        path.write_text(corrupt)
        with pytest.raises(ValueError):
            audit_activity(path, activity)


def test_physical_success_cannot_be_overridden_by_speed_or_mismatched_worlds():
    base = {"seed": 1, "world": "a", "validated": 8, "wrong_permits": 0, "failed_fits_at_release": 0,
            "wrong_accepts": 0, "collisions": 0, "validated_per_sim_min": 1.}
    faster = {**base, "validated_per_sim_min": 1.2}
    assert throughput(base, faster)["target_met"]
    for change in ({"validated": 7}, {"collisions": 1}, {"wrong_permits": 1},
                   {"failed_fits_at_release": 1}, {"wrong_accepts": 1}):
        assert not throughput(base, {**faster, **change})["target_met"]
    with pytest.raises(ValueError, match="initial"):
        throughput(base, {**faster, "world": "b"})


def test_lease_audit_rejects_overlapping_arm_claims_even_during_a_hold():
    request = {"event": "acquired", "sim_s": 1., "job": "J01", "arm": "R1", "keys": ["I"]}
    with pytest.raises(ValueError, match="simultaneous"):
        audit_resources([request, {**request, "arm": "R2"}], stopped=True)
