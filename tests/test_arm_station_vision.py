import cv2
import numpy as np
import pytest

from yolo_conveyor.arm_station.motion import Model
from yolo_conveyor.arm_station.vision import (
    BearingVision,
    CameraInput,
    Plane,
    local_frames,
)
from yolo_conveyor.bearing_replay.render import draw_bearing


def test_image_video_gallery(tmp_path):
    image = draw_bearing("back", 0, 901)
    png = tmp_path / "input.png"
    assert cv2.imwrite(str(png), image)
    reader = BearingVision(Plane(Model().config["camera"]))
    result = reader.observe([next(local_frames(png)).bgr])[0]
    assert result["part"] == "bearing" and result["observable"] == "back"
    assert result["confidence"] >= 0.70 and result["correction"] == "flip_to_front"
    assert len(result["candidate_mm"]) == 3 and result["angle_about_axis_deg"] is None
    video = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(
        str(video), cv2.VideoWriter_fourcc(*"FFV1"), 10, (256, 256)
    )
    for _ in range(3):
        writer.write(image)
    writer.release()
    packets = list(local_frames(video))
    assert [p.stamp.captured_at_s for p in packets] == [0, 0.1, 0.2]
    assert np.array_equal(packets[0].bgr, image)
    camera = CameraInput()
    for packet in packets:
        camera.publish(packet.stamp, packet.bgr)
    assert camera.acquire(3, timeout_s=0.1)[0].stamp == packets[0].stamp
    with pytest.raises(TimeoutError):
        camera.acquire(1, timeout_s=0.01)
    assert reader.observe([np.zeros_like(image)])[0]["decision"] == "HOLD"
    assert (
        reader.observe([draw_bearing("back", 18, 901)])[0]["reason"] == "ring_geometry"
    )


def test_plane_bounds():
    plane = Plane(Model().config["camera"])
    with pytest.raises(ValueError, match="outside"):
        plane.transform([500, 128])
    with pytest.raises(ValueError):
        Plane(dict(Model().config["camera"], pixel_to_plane=[[0, 0, 0]] * 3))


def test_archived_stamps_are_preserved(tmp_path):
    import json

    from yolo_conveyor.arm_station.vision import archive_frames
    from yolo_conveyor.bearing_replay.fixtures import generate_fixtures

    (fixture,) = generate_fixtures(tmp_path, ["stale"])
    manifest = tmp_path / "fixtures.json"
    manifest.write_text(json.dumps({"fixtures": [fixture.record()]}), encoding="utf-8")
    assert [p.stamp.frame_number for p in archive_frames(manifest, "stale", 1)] == [
        1,
        2,
        2,
    ]
