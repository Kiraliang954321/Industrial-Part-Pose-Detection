"""Policy boundary, independent endpoint and live grip interlocks."""

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.motion import MotionFault
from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v3.scene import Cell, Spec
from yolo_conveyor.multi_arm_cell.v4.handover import Trial, choose
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, cases, simulate


def test_policy_only_uses_camera_result_and_rejects_uncertain():
    assert choose("C", SimpleNamespace(pickable=True, face="back")) == "B"
    assert choose("C", SimpleNamespace(pickable=True, face="front")) == "A"
    for policy in "ABC":
        with pytest.raises(Uncertain):
            choose(policy, SimpleNamespace(pickable=True, face="side"))
        with pytest.raises(Uncertain):
            choose(policy, SimpleNamespace(pickable=False, face="back"))


def test_paired_design():
    plan = cases(10, 3)
    assert len(plan) == 54
    for i in range(0, len(plan), 3):
        group = plan[i:i + 3]
        assert [c["policy"] for c in group] == list("ABC")
        assert len({(c["seed"], c["recipe"], c["face"]) for c in group}) == 1


def test_endpoint_requires_independent_hold_and_position_and_face():
    ok = dict(receiver=True, donor=False, error_mm=2., angle_deg=4.)
    assert accepted(ok)
    for violation in [dict(receiver=False), dict(donor=True), dict(error_mm=2.01),
                      dict(angle_deg=4.01), dict(angle_deg=180.)]:
        assert not accepted(ok | violation)


requires_robot = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                    reason="prepare pinned Panda assets")


@requires_robot
def test_air_transfer_then_turn_and_regrasp(tmp_path):
    case = dict(seed=9401, recipe="gear_l", face="back", policy="C")
    row = simulate((tmp_path, case, False))
    assert row["result"] == "PASS" and row["branch"] == "B"
    checks = json.loads((tmp_path / "9401-C/checks.json").read_text())
    assert checks["shared"]["donor"] and checks["shared"]["receiver"]
    assert not checks["receiver"]["donor"] and checks["receiver"]["receiver"]
    assert checks["clear"]["angle_deg"] > 175
    assert accepted(checks["finish"])


@requires_robot
def test_unconfirmed_receiver_never_releases_donor(monkeypatch):
    stages = []
    with Cell(ASSETS, [Spec("gear_l", "back")], 9401) as cell:
        def log(event, **fields):
            if event == "stage":
                stages.append(fields["stage"])
        trial = Trial(cell, log, lambda label: None)
        monkeypatch.setattr(trial.b.arm, "gripping", lambda: False)
        with pytest.raises(MotionFault, match="continuous grip"):
            trial.execute("B")
        assert "shared" in stages and "air_release" not in stages
        assert trial.a.arm.gripping()
