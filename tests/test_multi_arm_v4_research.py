"""Fault injection boundaries and physical simulation on a fixed bearing pin."""

from dataclasses import asdict

import pytest

pytest.importorskip("mujoco")

from yolo_conveyor.multi_arm_cell.v2.perception import Detection
from yolo_conveyor.multi_arm_cell.v2.scene import Spec
from yolo_conveyor.multi_arm_cell.v4.direct import Direct, PinCell, score_pin
from yolo_conveyor.multi_arm_cell.v4.sensitivity import design, key, perturb
from yolo_conveyor.multi_arm_cell.v4.study import ASSETS


def test_injection_uses_copy_and_leaves_unknown_untouched():
    p = Detection("gear", "front", (.2, .3, .4), (0, 0, 4, 4), .9, .95,
                  (0., 0., 1.), tooth_phase_rad=.1)
    raw = asdict(p)
    assert perturb(p, "x", -3).xyz == pytest.approx((.197, .3, .4))
    assert perturb(p, "y", 5).xyz == pytest.approx((.2, .305, .4))
    rev = perturb(p, "invert", 0)
    assert rev.face == "back" and rev.axis == (0., 0., -1.) and rev.tooth_phase_rad is None
    assert asdict(p) == raw
    unknown = Detection("unknown", "uncertain", p.xyz, p.bbox, 0, 0, None)
    assert perturb(unknown, "invert", 0) is unknown


def test_fault_grid():
    plan = list(design(9601, 2))
    assert len(plan) == len(set(map(key, plan))) == 180
    assert sum(c["fault"] == "none" for c in plan) == 24
    assert sum(c["fault"] == "invert" for c in plan) == 12


@pytest.mark.skipif(not (ASSETS / "asset-manifest.json").is_file(), reason="requires Panda")
@pytest.mark.parametrize("mm", [0, 7])
def test_r2_mount_or_retreat(mm):
    events = []
    with PinCell(ASSETS, [Spec("bearing", "back")], 9699, shaft_offset=mm / 1000) as cell:
        trial = Direct(cell, lambda event, **kw: events.append(kw.get("stage")), lambda phase: None)
        outcome = trial.assemble("B")
        score = score_pin(cell)
        assert "B_insert" in events
        if mm:
            assert outcome == "BLOCKED" and "B_release" not in events
            assert score["retained"] and score["depth_mm"] < 0 and not score["assembled"]
        else:
            assert outcome == "SEATED" and score["assembled"]
            assert "B_release" in events and not score["retained"]
