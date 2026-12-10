import pytest

from yolo_conveyor.arm_station.motion import Model
from yolo_conveyor.arm_station.portable import MODELS, PortableGallery
from yolo_conveyor.arm_station.vision import PartInspector
from yolo_conveyor.bearing_replay.render import draw_bearing


def test_portable_actual_artifact():
    if not (MODELS / "bearing-onnx.json").exists():
        pytest.skip("local exported embedding not staged")
    pytest.importorskip("onnxruntime")
    net = PortableGallery()
    readings = net.observe([draw_bearing(face, 0, 18001) for face in ("front", "back")])
    assert [(r["reason"], r["face"]) for r in readings] == [
        ("ok", "front"),
        ("ok", "back"),
    ]


def test_screw_diagnostic_handles_empty():
    import numpy as np

    reader = PartInspector("screw_cv")
    r = reader.observe([np.full((320, 320, 3), 224, dtype=np.uint8)])[0]
    assert r["part"] == "empty" and r["decision"] == "HOLD"


def test_default_path_keeps_tcp_above_pick_plane():
    model = Model()
    start = model.inverse([203.55, 0, 88], roll_deg=-90)
    end = model.inverse([203.55, 0, 63], roll_deg=-90)
    pose = list(start)
    heights = []
    for target in model.above_plane_path(pose, [end]):
        changed = [i for i in range(6) if target[i] != pose[i]]
        assert len(changed) == 1
        (axis,) = changed
        direction = 1 if target[axis] > pose[axis] else -1
        while pose[axis] != target[axis]:
            pose[axis] += direction
            heights.append(model.forward(pose)["tcp_mm"][2])
    assert min(heights) >= 61 and tuple(pose) == end
    with pytest.raises(ValueError):
        Model(dict(model.config, axis_names="abcdef"))
