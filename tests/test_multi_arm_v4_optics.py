"""Regression checks for image-only donor correction and the pre-release barrier."""

from dataclasses import replace

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.recipes import BEARING
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.optics import StereoCell, StereoTrial, measure
from yolo_conveyor.multi_arm_cell.v4.sensitivity import SupplyFault
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS, accepted, evaluate


def test_missing_profile_is_not_a_face_decision():
    missing = np.zeros((300, 400, 3), np.uint8)
    with pytest.raises(Uncertain, match="blank"):
        measure([missing, missing], [{}, {}], BEARING)


@pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(), reason="requires Panda")
@pytest.mark.parametrize("fault,mm", [("invert", 0), ("y", 5), ("disagree", 0)])
def test_receiver_waits_for_stereo_confirmation(monkeypatch, fault, mm):
    events, checks = [], {}
    with StereoCell(ASSETS, [Spec("bearing", "front")], 9801) as cell:
        def record(event, **fields):
            events.append(dict(event=event, **fields))

        def snapshot(label):
            checks[label] = evaluate(cell)

        trial = StereoTrial(cell, record, snapshot)
        if fault == "disagree":
            inspect = trial.inspect_donor

            def mismatch(phase):
                reading = inspect(phase)
                return replace(reading, face="back") if phase == "after" else reading

            monkeypatch.setattr(trial, "inspect_donor", mismatch)
            with pytest.raises(Uncertain, match="unconfirmed"):
                trial.execute("B")
            assert not any(e.get("stage") in ("standby", "air_release") for e in events)
            assert trial.a.arm.gripping()
            return
        trial.vision = SupplyFault(cell, fault, mm, record)
        trial.execute("B")
        assert accepted(checks["finish"])
        assert checks["shared"]["donor"] and checks["shared"]["receiver"]
        assert not next(e["flip"] for e in events if e["event"] == "flip_decision")
        if mm:
            assert any(e.get("stage") == "recenter" for e in events)
            assert sum(e["event"] == "paired_path_clear" for e in events) == 2
