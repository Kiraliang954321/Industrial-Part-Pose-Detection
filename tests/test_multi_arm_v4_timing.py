"""Matched-delay and early-approach timing checks against the actual MuJoCo clock."""

import json

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v4.study import ASSETS
from yolo_conveyor.multi_arm_cell.v4.timing import WAIT_S


@pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(), reason="needs pinned Panda")
@pytest.mark.parametrize("mode,fault", [("wait", False), ("early", False), ("early", True)])
def test_timing_and_mount(tmp_path, monkeypatch, mode, fault):
    monkeypatch.syspath_prepend("scripts")
    from run_multi_arm_cell_v4_timing import simulate

    (tmp_path / mode).mkdir()
    case = dict(seed=10002, face="back", recipe="gear", mode=mode, wrong_phase=fault)
    row = simulate((tmp_path, case))
    events = json.loads(next(tmp_path.rglob("events.json")).read_text(encoding="utf8"))
    stages = [e for e in events if e["event"] == "stage"]
    indexed = next(e["s"] for e in events if e.get("phase") == "indexed")
    transfer = next(e["s"] for e in stages if e["stage"] == "gear_transfer")
    assert row["prepared"] and not row["collision"]
    if mode == "wait":
        assert next(e["s"] for e in stages if e["stage"] == "matched_wait") == indexed
        assert transfer - indexed == pytest.approx(WAIT_S)
    else:
        ready, = [e for e in stages if e["stage"] == "carrier_ready"]
        park = next(e for e in stages if e["arm"] == "R2" and e["stage"] == "park")
        assert not ready["loaded"] and not park["loaded"] and ready["s"] == park["s"]
        assert next(e for e in events if e["event"] == "approach_complete")["overlap_steps"] > 0
        assert next(e["s"] for e in stages if e["stage"] == "carrier_pick") == indexed
        assert ready["s"] < indexed < transfer < indexed + WAIT_S
        assert row["carrier_held"] and row["r3_streak"] < 12 and row["r3_peak_n"] < 5
    if fault:
        assert row["pin_contact"] and row["retreated"] and not row["release_command"]
        assert row["retained"] and row["depth_mm"] < 0 and not row["installed"]
    else:
        assert row["installed"] and row["released"] and row["supported"]
