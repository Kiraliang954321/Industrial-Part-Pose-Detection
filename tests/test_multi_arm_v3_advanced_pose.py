"""Profile and fluorescent observations use only fixed-camera pixels on replay."""

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.observation import Uncertain
from yolo_conveyor.multi_arm_cell.v2.pipeline import Pipeline
from yolo_conveyor.multi_arm_cell.v3.advanced_pose import (
    AdvancedVision,
    LayerInspection,
)
from yolo_conveyor.multi_arm_cell.v3.advanced_pose_scene import advanced_stock
from yolo_conveyor.multi_arm_cell.v3.datum import illuminated
from yolo_conveyor.multi_arm_cell.v3.scene import Cell

ASSETS = Path("data/robot-assets/panda-a662de6")
pytestmark = pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(),
                                reason="prepare pinned Panda assets")


def _settle(cell):
    flow = Pipeline(cell, None, 1, lambda event: None)
    flow.clock.run(flow.arms["R1"].settle(1.5, "settling"))


@pytest.mark.parametrize("recipe,angle,seed,marked", [
    ("gear", 34.7, 8301, False), ("gear_l", 58.2, 8302, False),
    ("gear", 41.3, 8303, True), ("gear", 71.6, 8304, True),
    ("gear_l", 97.2, 8319, True), ("gear", 145.3, 8301, True),
])
def test_continuous_pose_rgb_replay(recipe, angle, seed, marked):
    args = SimpleNamespace(scenario="incline", count=1, recipe=recipe, angle_deg=angle, datum=marked)
    with Cell(ASSETS, advanced_stock(args), seed, datum=marked) as cell:
        _settle(cell)
        images = {name: cell.capture(name) for name in ("A", "A_profile")}
        uv = {name: illuminated(cell, None, name)
              for name in ("A", "uv_A_0", "uv_A_1", "uv_A_2", "uv_A_3")} if marked else {}
        cameras = {name: cell.calibration(name) for name in images.keys() | uv.keys()}
        xyz = cell.data.xpos[cell.parts[0]].copy()
        axis = cell.data.xmat[cell.parts[0]].reshape(3, 3)[:, 2].copy()
    vision = AdvancedVision(images.__getitem__, cameras.__getitem__, "incline")
    if marked:
        vision.datum_capture = uv.__getitem__
    observed, = vision.scan()
    assert observed.recipe == recipe and observed.pickable
    assert abs(observed.tilt_deg - angle) < 2.
    assert np.dot(observed.axis, axis) > math.cos(math.radians(2.))
    assert np.linalg.norm(np.subtract(observed.xyz, xyz)) < .001
    images["A_profile"][:] = 0
    with pytest.raises(Uncertain):
        vision.scan()


def test_adjacent_towers_reveal_new_track_and_reject_multi_pick():
    args = SimpleNamespace(scenario="stack", count=4)
    with Cell(ASSETS, advanced_stock(args), 8411) as cell:
        _settle(cell)
        observed = AdvancedVision(cell.capture, cell.calibration, "stack").scan()
    column, adjacent = sorted(observed, key=lambda p: p.layers, reverse=True)
    assert column.layers == 3 and column.recipe == "gear"
    assert adjacent.layers == 1 and adjacent.recipe == "bearing"
    assert column.pickable and adjacent.pickable
    lower = replace(column, track=99, layers=2, recipe="bearing",
                    xyz=(*column.xyz[:2], column.xyz[2] - .014))
    source = SimpleNamespace(scan=lambda: [lower, adjacent])
    events = []
    inspection = LayerInspection(source, lambda event, job, **fields: events.append((event, fields)))
    inspection.rescan(None, column, observed)
    assert events[-1][0] == "rescanned" and events[-1][1]["revealed"] == 99
    for bad in (replace(lower, track=column.track), replace(lower, layers=1), column):
        source.scan = lambda bad=bad: [bad, adjacent]
        with pytest.raises(Uncertain):
            inspection.rescan(None, column, observed)
