import numpy as np
import pytest

from yolo_conveyor.edge_runtime.a1 import prepare, decode
from yolo_conveyor.edge_runtime.camera import LatestFrame


def output(*items):
    pred = np.zeros((1, 10, 8400), np.float32)
    for i, (box, cls, score) in enumerate(items):
        pred[0, :4, i] = box
        pred[0, 4 + cls, i] = score
    return pred


def test_letterbox_rgb_and_restore_1080p():
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[:, :, :] = (10, 20, 30)
    x, transform = prepare(image)
    assert x.shape == (1, 640, 640, 3)
    assert x.dtype == np.uint8 and x.flags.c_contiguous
    assert tuple(x[0, 0, 0]) == (114, 114, 114)
    assert tuple(x[0, 140, 0]) == (30, 20, 10)
    assert transform.restore([0, 140, 640, 500]) == [0, 0, 1920, 1080]


def test_square_image_identity_coordinates():
    _, t = prepare(np.zeros((640, 640, 3), np.uint8))
    assert t.restore([1, 2, 300, 400]) == [1, 2, 300, 400]


def test_decode_classwise_nms_and_threshold():
    _, t = prepare(np.zeros((640, 640, 3), np.uint8))
    p = output(([300, 300, 100, 100], 0, .95),
               ([300, 300, 100, 100], 0, .8),
               ([300, 300, 100, 100], 3, .9),
               ([100, 100, 50, 50], 1, .19))
    r = decode(p, t)
    assert [d["label"] for d in r] == ["bearing_front", "gear_front"]
    assert r[0]["xyxy"] == [250, 250, 350, 350]
    assert decode(p.transpose(0, 2, 1), t) == r


def test_no_detection_and_padding_only_box():
    _, t = prepare(np.zeros((1080, 1920, 3), np.uint8))
    assert decode(output(), t) == []
    assert decode(output(([300, 30, 100, 40], 0, .9)), t) == []


def test_reject_bad_model_output():
    _, t = prepare(np.zeros((640, 640, 3), np.uint8))
    with pytest.raises(ValueError, match="shape"):
        decode(np.zeros((1, 7, 8400)), t)
    p = output()
    p[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="Non-finite"):
        decode(p, t)


def test_latest_frame_skips_stale_and_never_repeats():
    slot = LatestFrame()
    first = np.zeros((2, 2, 3), np.uint8)
    last = np.ones((2, 2, 3), np.uint8)
    slot.publish(first, 1)
    slot.publish(first, 2)
    slot.publish(last, 3)
    frame = slot.wait_after(1, 0.01)
    assert frame.seq == 3 and frame.delivered_at == 3
    assert frame.image is last
    assert slot.count == 3
    with pytest.raises(TimeoutError):
        slot.wait_after(3, 0.01)
    slot.fail("unplugged")
    slot.fail("capture stopped")
    with pytest.raises(RuntimeError, match="unplugged"):
        slot.wait_after(2, 0.01)
