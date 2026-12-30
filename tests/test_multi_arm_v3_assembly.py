"""Run actual optical pickup, phase correction, guarded insertion and recovery."""

import json
from pathlib import Path

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v3.cli import episode, options

ASSETS = Path("data/robot-assets/panda-a662de6")
pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="prepare pinned Panda assets")


def run(tmp_path, *extra):
    target = tmp_path / "episode"
    args = options(["--headless", "--output", str(target), "--scenario", "single",
                    "--seed", "42", *extra])
    summary, _ = episode(args)
    assert summary["collisions"] == summary["wrong_accepts"] == summary["wrong_permits"] == 0
    facts = json.loads((target / "evaluator.json").read_text(encoding="utf-8"))
    events = (target / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return summary, facts["jobs"][0]["physical"], [json.loads(line) for line in events]


@pytest.mark.parametrize("recipe", ["gear", "gear_l"])
def test_indexed_fixture_seats_and_unloads(tmp_path, recipe):
    summary, part, events = run(tmp_path, "--recipe", recipe, "--face", "back")
    assert summary["validated"] == 1
    assert part["fit_at_release"] and part["assembled"] and part["collected"]
    assert part["supported"] and part["released"] and part["still"]
    assert part["radial_mm"] < part["clearance_mm"]
    assert 5 < part["engaged_mm"] < 7
    assert 1 < part["pin_engaged_mm"] < 2.4
    assert 0 <= part["phase_error_deg"] <= 3
    kinds = [event["event"] for event in events]
    assert kinds.index("turned") < kinds.index("released") < kinds.index("assembly")
    assert "locator_contact" not in kinds


def test_half_pitch_pin_contact_retreats_held_and_isolates(tmp_path):
    summary, part, events = run(tmp_path, "--recipe", "gear", "--fault", "wrong-phase")
    assert summary["validated"] == 0 and summary["outcomes"] == ["REJECTED"]
    assert part["handoff_ok"] and part["isolated"]
    history = [event.get("stage", event["event"]) for event in events]
    assert history.index("D2_insert") < history.index("locator_contact") < history.index("D2_retreat_held")
    assert history.index("D2_retreat_held") < history.index("blocked") < history.index("quarantined")
    assert {"D2_release", "released", "assembly", "unloaded"}.isdisjoint(history)


@pytest.mark.parametrize(("recipe", "teeth"), [("gear", 18), ("gear_l", 22)])
def test_loaded_transmission_measures_the_workpiece_and_passive_output(tmp_path, recipe, teeth):
    summary, part, events = run(tmp_path, "--process", "mesh", "--recipe", recipe)
    assert summary["validated"] == 1
    stats = part["transmission"]
    assert stats["passed"] and not stats["direct_drive_contact"]
    assert stats["measured_ratio"] == pytest.approx(-teeth / 12, rel=.05)
    assert stats["loaded_samples"] > 10 and stats["peak_tooth_n"] > .0001
    assert part["fit_at_release"] and part["assembled"] and part["collected"]
    kinds = [event["event"] for event in events]
    assert kinds.index("released") < kinds.index("mesh_start") < kinds.index("mesh_end")
    assert kinds.index("mesh_end") < kinds.index("assembly") < kinds.index("unloaded")


def test_empty_fixture_cannot_drive_pinion():
    from yolo_conveyor.multi_arm_cell.motion import MotionFault
    from yolo_conveyor.multi_arm_cell.v2.actions import Actions
    from yolo_conveyor.multi_arm_cell.v2.clock import Clock
    from yolo_conveyor.multi_arm_cell.v2.recipes import GEAR
    from yolo_conveyor.multi_arm_cell.v3.mesh import spin
    from yolo_conveyor.multi_arm_cell.v3.scene import Cell, Spec

    # The gear stays in A, leaving only the motor and the passive output at D2.
    def sink(*args, **kwargs):
        pass

    with Cell(ASSETS, (Spec("gear", "front"),), 42, process="mesh") as cell:
        with pytest.raises(MotionFault, match="encoder ratio"):
            Clock(cell, sink).run(spin(Actions(cell.arms["R3"]), GEAR, sink))
        assert abs(cell.data.joint("output_D2").qpos[0]) < 1e-5


def test_wrist_force_controls_bearing_seat(tmp_path):
    summary, part, events = run(tmp_path, "--process", "force", "--recipe", "bearing")
    assert summary["validated"] == 1
    assert part["radial_mm"] < part["clearance_mm"] < .4
    seat = part["force_seat"]
    assert seat["passed"] and seat["dwell_s"] >= .15
    assert seat["seat_load_n"] == pytest.approx(.55, abs=.08)
    assert seat["wrist_n"] == pytest.approx(seat["seat_load_n"], abs=.05)
    assert next(e for e in events if e["event"] == "force_seated")["dwell_s"] >= .15


def test_early_force_reaction_is_not_a_seat(tmp_path):
    summary, part, events = run(tmp_path, "--process", "force", "--recipe", "bearing",
                                "--shaft-offset-mm", "1.5")
    assert summary["outcomes"] == ["REJECTED"] and part["isolated"]
    assert any(e["event"] == "force_sample" and e["blocked"] and e["gap_mm"] > 5 for e in events)
    assert "force_seat" not in part and not any(e["event"] == "released" for e in events)
