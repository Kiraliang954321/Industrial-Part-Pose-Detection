"""The shaft carrier is an independently movable load, including in fault trials."""

import json

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.recipes import GEAR_L
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.cooperative import CooperativeCell, score_pair, shaft_offset
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS

pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="requires pinned Panda assets")


def test_unheld_carrier_cannot_pass_and_blank_view_rejected():
    with CooperativeCell(ASSETS, [Spec("gear_l", "front")], 10003) as cell:
        assert len(cell.free_joints) == 2
        assert cell.model.geom("shaft_B").bodyid[0] == cell.carrier
        assert cell.model.geom("support_B").bodyid[0] == cell.carrier
        score = score_pair(cell, GEAR_L)
        assert not score["carrier_held"] and not score["assembled"]
        with pytest.raises(Uncertain, match="shaft"):
            shaft_offset(np.zeros((640, 640, 3), np.uint8), cell.calibration("B"), GEAR_L.shaft)


@pytest.mark.parametrize("fault", [False, True])
def test_free_carrier_install_or_withdraw(tmp_path, fault, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from run_multi_arm_cell_v4_cooperative import simulate

    (tmp_path / "held").mkdir()
    case = dict(seed=10004, face="back", recipe="gear_l", mode="held", wrong_phase=fault)
    row = simulate((tmp_path, case, False))
    saved = next(tmp_path.rglob("summary.json"))
    assert json.loads(saved.read_text(encoding="utf-8")) == row
    checks = json.loads((saved.parent / "checks.json").read_text(encoding="utf-8"))
    assert checks["shared"]["donor"] and checks["shared"]["receiver"]
    assert checks["presented"]["carrier_held"] and checks["B_insert"]["carrier_held"]
    assert row["carrier_held"] and not row["collision"] and row["prepared"]
    assert row["r3_peak_n"] < 5 and row["r3_streak"] < 12
    if fault:
        assert row["retreated"] and row["pin_contact"] and not row["release_command"]
        assert row["retained"] and row["depth_mm"] < 0 and not row["installed"]
    else:
        assert row["installed"] and row["released"] and row["supported"]
        assert all(checks[k]["assembled"] for k in ("parked", "seated"))
        assert 5 < row["depth_mm"] < 7 and row["phase_deg"] <= 3
