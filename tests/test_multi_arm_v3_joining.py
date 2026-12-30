"""Contact evidence and independent optical checks on a full three-arm cycle."""

import pytest
from test_multi_arm_v3_assembly import pytestmark, run

__all__ = ["pytestmark"]


@pytest.mark.parametrize("process", ["precision", "press", "thread"])
def test_force_cartridge(tmp_path, process):
    summary, part, events = run(tmp_path, "--process", process, "--recipe", "bearing",
                                "--clearance-um", "10")
    assert summary["validated"] == 1 and part["collected"]
    assert part["force_seat"]["passed"] and part["force_seat"]["dwell_s"] >= .15
    if process == "precision":
        assert part["clearance_mm"] == pytest.approx(.010)
        assert part["radial_mm"] < .010
    elif process == "press":
        assert part["press"]["loaded_samples"] and sum(part["press"]["compression_um"]) > 100
    else:
        data = part["thread"]
        assert data["loaded_samples"] > 10 and abs(data["return_mm"]) < .35
        assert data["lead_mm"] == pytest.approx(2., abs=.1)
        assert [e["reverse"] for e in events if e["event"] == "thread_end"] == [False, True]


def test_absolute_datum_on_inclined_large_gear(tmp_path):
    summary, part, events = run(tmp_path, "--scenario", "incline", "--recipe", "gear_l",
                                "--angle-deg", "82.8", "--datum", "--seed", "8319")
    assert summary["validated"] == 1
    assert {"A", "B", "D3"} <= {x["zone"] for x in part["datum"] if x["rotation_deg"] < 5}
    assert all(abs(x["yaw_deg"]) <= 5 for x in part["datum"] if x["zone"] in ("B", "D3"))
    assert all(e["views"] >= 2 for e in events if e["event"] == "datum")


def test_datum_loss_prevents_release(tmp_path):
    summary, _, events = run(tmp_path, "--datum", "--fault", "missing-code")
    assert summary["hold"] and summary["validated"] == 0
    assert any(e["event"] == "datum_unavailable" and e["zone"] == "B" for e in events)
    assert not any(e["event"] == "released" for e in events)
