"""RGB-only picking must generalize across a scatter, including touching distractors."""

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.perception import Vision
from yolo_conveyor.multi_arm_cell.v2.recipes import RECIPES
from yolo_conveyor.multi_arm_cell.v2.scene import Cell, batch

ASSETS = Path("data/robot-assets/panda-a662de6")


@pytest.mark.parametrize("seed", [10, 11, 12])
def test_mixed_scatter_detected_from_images_alone(seed):
    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets")
    parts = batch(8, "mixed", seed)
    with Cell(ASSETS, parts, seed) as cell:
        assert list(cell.model.eq_type) == [cell.mj.mjtEq.mjEQ_JOINT] * 3
        cell.mj.mj_step(cell.model, cell.data, nstep=350)
        vision = Vision(cell.capture, cell.calibration)
        detections = vision.scan()
        assert len(detections) == len(parts)
        assert sum(p.pickable for p in detections) >= 6
        assert len({p.track for p in detections}) == 8
        for part, body in zip(parts, cell.parts):
            center = cell.data.xpos[body]
            matches = [p for p in detections if np.linalg.norm(center - p.xyz) < .002]
            assert len(matches) == 1
            assert matches[0].recipe == part.recipe
            assert matches[0].face == part.face
            if matches[0].tooth_phase_rad is not None:
                rotation = cell.data.xmat[body].reshape(3, 3)
                true_phase = np.arctan2(rotation[1, 0], rotation[0, 0])
                teeth = RECIPES[part.recipe].teeth
                delta = matches[0].tooth_phase_rad - true_phase
                assert abs(np.angle(np.exp(1j * delta * teeth)) / teeth) < np.radians(1.)
        repeated = vision.scan()
        assert {d.track for d in repeated} == {d.track for d in detections}
        blank = Vision(lambda name: np.zeros((640, 640, 3), np.uint8), cell.calibration)
        with pytest.raises(Uncertain):
            blank.scan()


def test_standing_rims_are_located_without_promoting_unknown_stock():
    from yolo_conveyor.multi_arm_cell.v2.scene import Spec

    if not (ASSETS / "asset-manifest.json").is_file():
        pytest.skip("prepare pinned Panda assets")
    parts = batch(4, "side", 325) + (Spec("unknown", "front"),)
    with Cell(ASSETS, parts, 325) as cell:
        cell.mj.mj_step(cell.model, cell.data, nstep=1500)
        found = Vision(cell.capture, cell.calibration).scan()
        assert len(found) == 5
        for body in cell.parts[:-1]:
            center = cell.data.xpos[body]
            axis = cell.data.xmat[body].reshape(3, 3)[:, 2]
            match = min(found, key=lambda d: np.linalg.norm(center - d.xyz))
            assert match.face == "side" and match.recipe == "bearing"
            assert np.dot(axis, match.axis) > .98
            assert np.linalg.norm(center - match.xyz) < .001
        assert sum(d.recipe == "unknown" and not d.pickable for d in found) == 1


def test_visible_axes_and_wrapped_tooth_phase_must_be_consistent():
    from dataclasses import replace

    from yolo_conveyor.multi_arm_cell.v2.inspection import consistent
    from yolo_conveyor.multi_arm_cell.v2.perception import Detection

    gear = Detection("gear", "front", (0., .1, .8), (1, 1, 30, 30), .92, .95,
                     (0., 0., 1.), tooth_phase_rad=np.radians(9.8))
    assert consistent([gear, replace(gear, tooth_phase_rad=np.radians(-9.8)), gear])
    assert not consistent([gear, replace(gear, tooth_phase_rad=np.radians(3.)), gear])
    assert not consistent([gear, replace(gear, tooth_phase_rad=None), gear])
    assert not consistent([gear, replace(gear, axis=(1., 0., 0.)), gear])
