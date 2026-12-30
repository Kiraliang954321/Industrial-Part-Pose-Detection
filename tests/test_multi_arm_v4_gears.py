"""R2 fixed-B indexed gear fixture and paired withdrawal checks."""

import math
from xml.etree import ElementTree as ET

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v2.recipes import GEAR, GEAR_L
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.gears import GearCell, GearTrial, score_gear
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate

pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="requires pinned Panda assets")


@pytest.mark.parametrize("recipe", [GEAR, GEAR_L])
def test_half_pitch_only_changes_b_locators(recipe):
    def setup(fault):
        with GearCell(ASSETS, [Spec(recipe.name, "front")], 10001, half_pitch=fault) as cell:
            root = ET.fromstring(cell.xml)
            for geom in root.findall("worldbody/geom"):
                if geom.get("name") in ("pin_B_0", "pin_B_1", "rail_B"):
                    for key in ("pos", "quat"):
                        geom.attrib.pop(key)
            def xy(name):
                return cell.data.geom_xpos[cell.model.geom(name).id, :2].copy()

            pin = xy("pin_B_1") - xy("shaft_B")
            np.testing.assert_allclose(pin, xy("shaft_B") - xy("pin_B_0"), atol=1e-8)
            return ET.tostring(root), cell.data.qpos.copy(), math.atan2(-pin[0], pin[1])

    a, b = setup(False), setup(True)
    assert a[0] == b[0]
    np.testing.assert_array_equal(a[1], b[1])
    assert b[2] - a[2] == pytest.approx(math.pi / recipe.teeth, abs=2e-6)


@pytest.mark.parametrize("fault", [False, True])
def test_stereo_flip_index_and_insert_or_retain(fault):
    events, checks = [], {}
    with GearCell(ASSETS, [Spec("gear_l", "back")], 10004, half_pitch=fault) as cell:
        def record(event, **fields):
            events.append(dict(event=event, **fields))

        def snapshot(label):
            checks[label] = (score_gear(cell, GEAR_L) if label in ("parked", "seated")
                             else evaluate(cell))

        trial = GearTrial(cell, record, snapshot, "gear_l")
        outcome = trial.assemble()
        stages = [e.get("stage") for e in events]
        assert checks["shared"]["donor"] and checks["shared"]["receiver"]
        assert accepted(checks["finish"]) and accepted(checks["indexed"])
        assert any(e["event"] == "index" for e in events)
        assert next(e["flip"] for e in events if e["event"] == "flip_decision")
        assert "B_insert" in stages
        if fault:
            assert outcome == "BLOCKED" and "B_release" not in stages
            assert any(e["event"] == "locator_contact" for e in events)
            assert "B_retreat_held" in stages
            score = score_gear(cell, GEAR_L)
            assert score["retained"] and score["depth_mm"] < 0 and not score["assembled"]
        else:
            assert outcome == "SEATED" and "B_release" in stages
            assert all(checks[k]["assembled"] for k in ("parked", "seated"))
