"""Calibrated pixel-only replays and an actual R1→R2 tilt recovery."""

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v2.pipeline import Pipeline
from yolo_conveyor.multi_arm_cell.v3.pose import PosePipelineMixin, PoseVision
from yolo_conveyor.multi_arm_cell.v3.scene import Cell, Spec

ASSETS = Path("data/robot-assets/panda-a662de6")
pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="prepare pinned Panda assets")


class RecoveryPipeline(PosePipelineMixin, Pipeline):
    pass


@pytest.mark.parametrize("recipe,face,seed", [
    ("gear_l", "side", 8302), ("gear", "tilt6", 8301), ("gear", "tilt10", 9321),
])
def test_side_profile_replay_without_simulator_access(recipe, face, seed):
    with Cell(ASSETS, (Spec(recipe, face),), seed) as cell:
        flow = RecoveryPipeline(cell, None, 1, lambda event: None)
        flow.clock.run(flow.arms["R1"].settle(1.5, "settling"))
        names = ("A", "A_oblique", "A_reverse", "A_cross")
        frames = {name: cell.capture(name) for name in names}
        cameras = {name: cell.calibration(name) for name in names}
        expected = cell.data.xmat[cell.parts[0]].reshape(3, 3)[:, 2].copy()
        center = cell.data.xpos[cell.parts[0]].copy()

    estimate, = PoseVision(frames.__getitem__, cameras.__getitem__).scan()
    assert estimate.pickable and estimate.face == "side" and estimate.recipe == recipe
    assert estimate.tooth_phase_rad is None
    assert np.dot(expected, estimate.axis) > math.cos(math.radians(6))
    if face.startswith("tilt"):
        assert abs(math.degrees(math.asin(estimate.axis[2])) - int(face[4:])) < 2.
    assert np.linalg.norm(center - estimate.xyz) < .0012


def test_tilted_gear_contact_recovery_and_fresh_image():
    class Recovered(Exception):
        pass

    events = []

    def record(event):
        events.append(event)
        if event["event"] == "recovered":
            raise Recovered

    with Cell(ASSETS, (Spec("gear", "tilt10"),), 8301) as cell:
        flow = RecoveryPipeline(cell, PoseVision(cell.capture, cell.calibration), 1, record)
        with pytest.raises(Recovered):
            flow.run()
        assert cell.supported("I", cell.parts[0])
        assert cell.data.xmat[cell.parts[0], 8] > .999
    assert not any(e["event"] in ("collision", "hold") for e in events)
    assert any(e["event"] == "stage" and e["arm"] == "R2" and e["stage"] == "I_tip"
               for e in events)
    before, after = [e for e in events if e["event"] == "observation" and e["zone"] == "I"]
    assert before["estimate"]["face"] == "side" and after["estimate"]["face"] == "front"
    assert min(after["frames"]) > max(before["frames"])
