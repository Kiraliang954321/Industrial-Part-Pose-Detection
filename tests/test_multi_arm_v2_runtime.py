"""MuJoCo-only regression cases. No device controls or network calls."""

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v2.cli import episode, options

ASSETS = Path("data/robot-assets/panda-a662de6")
pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="prepare pinned Panda assets")


def run(tmp_path, *args):
    path = tmp_path / "run"
    summary, restart = episode(options(["--headless", "--output", str(path), *args]))
    assert restart is None
    facts = json.loads((path / "evaluator.json").read_text(encoding="utf-8"))
    events = [json.loads(line) for line in (path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert summary["collisions"] == 0
    return summary, facts, events


def test_real_edge_pick_tip_inspection_fit_and_removal(tmp_path):
    summary, facts, events = run(tmp_path, "--scenario", "single", "--face", "side", "--seed", "510")
    assert summary["validated"] == 1 and summary["wrong_accepts"] == 0
    assert 60 < facts["stock"][0]["initial"]["tilt_deg"] < 90
    physical = facts["jobs"][0]["physical"]
    assert physical["correct_pick"] and physical["handoff_ok"]
    assert physical["supported"] and physical["released"] and physical["collected"]
    assert physical["radial_mm"] < physical["clearance_mm"]
    assert 5 < physical["engaged_mm"] < 7
    kinds = [e["event"] for e in events]
    ordered = ["selected", "rescanned", "tipped", "recovered", "compensation",
               "released", "assembly", "unloaded"]
    assert [e for e in kinds if e in ordered] == ordered
    assert [e["zone"] for e in events if e["event"] == "vacated"] == ["I", "B"]
    assert len([e for e in events if e["event"] == "wrist"]) > 100


def test_unrecognised_last_part_keeps_its_denominator_while_downstream_drains(tmp_path, monkeypatch):
    from yolo_conveyor.multi_arm_cell.v2 import cli
    from yolo_conveyor.multi_arm_cell.v2.scene import Spec

    # Two planned tasks, but only one supported profile in the actual tray.
    # Replace the initial batch only. Scan, selection, physics and scoring run unchanged.
    parts = (Spec("bearing", "front"), Spec("unknown", "front"))
    monkeypatch.setattr(cli, "batch", lambda count, scenario, seed: parts)
    summary, facts, events = run(tmp_path, "--count", "2", "--parallel", "--seed", "568")
    assert summary["outcomes"] == ["COMPLETE", "DEFERRED"]
    assert summary["validated"] == 1 and summary["planned"] == 2 and not summary["hold"]
    assert not summary["wrong_permits"] and not summary["wrong_accepts"]
    assert facts["jobs"][1]["owner"] == "A" and facts["jobs"][1]["token"] is None
    assert facts["stock"][1]["job"] is None
    assert [e["job"] for e in events if e["event"] == "selected"] == ["J01"]
    assert [e["event"] for e in events if e["event"] in ("deferred", "unloaded")] == [
        "deferred", "unloaded"]


@pytest.mark.parametrize("fault", ["black-A", "drop", "wrong-recipe"])
def test_unconfirmed_pick_or_identity_retains_all_jobs_and_saves_world(tmp_path, fault):
    summary, facts, events = run(tmp_path, "--count", "3", "--fault", fault, "--seed", "511")
    assert summary["outcomes"] == ["HOLD", "SKIPPED_HOLD", "SKIPPED_HOLD"]
    assert not summary["validated"]
    assert not any(e["event"] == "permit" for e in events)
    assert events[-1]["event"] == "hold"
    state = np.load(tmp_path / "run" / "hold_state.npy")
    assert np.isfinite(state).all() and len(state) > 100
    if fault == "drop":
        assert facts["jobs"][0]["owner"] == "UNKNOWN"
        assert facts["jobs"][0]["last_owner"] == "A"
    if fault == "black-A":
        assert not any(e["event"] == "selected" for e in events)


def test_single_owner_native_rgb_and_paused_step(tmp_path, monkeypatch):
    import glfw

    from yolo_conveyor.multi_arm_cell.v2.native import Native
    from yolo_conveyor.multi_arm_cell.v2.perception import Vision
    from yolo_conveyor.multi_arm_cell.v2.pipeline import Pipeline
    from yolo_conveyor.multi_arm_cell.v2.recording import Journal
    from yolo_conveyor.multi_arm_cell.v2.scene import Cell, batch
    from yolo_conveyor.multi_arm_cell.v2.viewer import Display

    specs = batch(3, "complex", 424)
    args = options(["--viewer", "--count", "3", "--seed", "424"])
    with Cell(ASSETS, specs, 424) as cell:
        raw = cell.capture("A")
        cell.close_renderer()
        with Native(cell, visible=False) as native:
            np.testing.assert_array_equal(native.capture("A"), raw)
            vision = Vision(native.capture, cell.calibration)
            display = Display(native, args)
            with Journal(tmp_path, cell, specs, vision) as journal:
                flow = Pipeline(cell, vision, 3, journal.event)
                display.attach(flow, journal)
                keys = iter([glfw.KEY_N, glfw.KEY_X])
                monkeypatch.setattr(display, "_poll", lambda: display.controls.key(next(keys)))
                flow.run()
                assert flow.hold == "operator stop"
                assert flow.now == pytest.approx(cell.model.opt.timestep)
                display.controls.key(glfw.KEY_RIGHT)
                display.controls.key(glfw.KEY_R)
                assert display.finish() == 425
