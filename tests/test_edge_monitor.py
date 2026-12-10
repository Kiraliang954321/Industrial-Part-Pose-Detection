import threading
import time
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from yolo_conveyor.edge_runtime import monitor
from yolo_conveyor.edge_runtime.camera import LatestFrame


def wait_for(check, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.005)
    pytest.fail("Timed out waiting for pipeline transition")


@pytest.fixture
def rig(monkeypatch):
    instances = []
    events = []
    release_camera = threading.Event()
    release_camera.set()

    class Detector:
        def __init__(self, model):
            events.append("model init")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            events.append("model released")

        def predict(self, image):
            candidates = [{"class_id": 3, "label": "gear_front", "confidence": .9,
                           "xyxy": [10., 40., 60., 60.]}]
            return candidates, {"preprocess_ms": 1, "inference_ms": 2,
                                "postprocess_ms": 3, "processing_ms": 6}

    class Camera:
        def __init__(self, device):
            self.latest = LatestFrame()
            self.mode = {"width": 96, "height": 64, "fourcc": "MJPG", "reported_fps": 30}
            self.release_error = None

        def __enter__(self):
            events.append("camera opened")
            instances.append(self)
            return self

        def __exit__(self, *exc):
            events.append("camera releasing")
            assert exc == (None, None, None)
            assert release_camera.wait(3)
            if self.release_error:
                raise RuntimeError(self.release_error)
            events.append("camera released")

        def deliver(self):
            self.latest.publish(np.zeros((64, 96, 3), np.uint8), time.monotonic())

    monkeypatch.setattr(monitor, "A1Detector", Detector)
    monkeypatch.setattr(monitor, "Camera", Camera)
    pipeline = monitor.Monitor()
    yield pipeline, instances, events, release_camera
    release_camera.set()
    pipeline.stop()
    wait_for(lambda: pipeline.status()["state"] in {"idle", "error"})


def test_shared_preview_latest_results_and_manual_lifecycle(rig):
    pipeline, cameras, events, release_camera = rig
    assert pipeline.status()["state"] == "idle" and events == []
    assert pipeline.stop()["physical_gate"] == "CLOSED"
    with pytest.raises(RuntimeError, match="not active"):
        pipeline.subscribe()
    pipeline.start()
    pipeline.start()
    wait_for(lambda: cameras)
    cameras[0].deliver()
    wait_for(lambda: pipeline.status()["state"] == "running")
    metrics = pipeline.status()["metrics"]
    assert metrics["encoded_frames"] == 0 and metrics["processed_frames"] == 1
    assert pipeline.status()["camera"]["mode"] == cameras[0].mode

    first, second = pipeline.subscribe(), pipeline.subscribe()
    cameras[0].deliver()
    seq, jpeg = pipeline.next_jpeg(first, 0, timeout=2)
    assert pipeline.next_jpeg(second, 0, timeout=0) == (seq, jpeg)
    assert pipeline.next_jpeg(first, seq, timeout=.01) is None
    live = pipeline.status()
    assert live["metrics"]["processed_frames"] == live["metrics"]["camera_frames"] == 2
    assert live["metrics"]["encoded_frames"] == 1 and live["stream_clients"] == 2
    assert live["metrics"]["inference_ms"] == 2 and live["metrics"]["detection_fps"] > 0
    assert live["detections"][0]["label"] == "gear_front" and live["frame_seq"] == seq
    assert cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR).shape == (64, 96, 3)
    pipeline.unsubscribe(first)
    pipeline.unsubscribe(first)
    assert pipeline.status()["stream_clients"] == 1

    release_camera.clear()
    assert pipeline.stop()["state"] == "stopping"
    wait_for(lambda: "camera releasing" in events)
    assert pipeline.start()["state"] == "stopping"
    assert pipeline.status()["detections"] == []
    with pytest.raises(StopIteration):
        pipeline.next_jpeg(second, seq)
    release_camera.set()
    wait_for(lambda: pipeline.status()["state"] == "idle")
    assert events == ["model init", "camera opened", "camera releasing",
                      "camera released", "model released"]
    assert pipeline.status()["camera"]["state"] == "closed"
    assert pipeline.start()["session_id"] == 2
    wait_for(lambda: len(cameras) == 2)
    with pytest.raises(StopIteration):
        pipeline.next_jpeg(second, 0)
    assert pipeline.status()["metrics"]["encoded_frames"] == 0


def test_capture_failure_retains_reason_and_can_restart_after_release(rig):
    pipeline, cameras, events, _ = rig
    pipeline.start()
    wait_for(lambda: cameras)
    cameras[0].latest.fail("Cannot open V4L2 camera")
    wait_for(lambda: pipeline.status()["state"] == "error")
    status = pipeline.stop()
    assert status["error"] == "Cannot open V4L2 camera" and status["restartable"]
    assert events[-2:] == ["camera released", "model released"]
    pipeline.start()
    wait_for(lambda: len(cameras) == 2)
    cameras[1].deliver()
    wait_for(lambda: pipeline.status()["state"] == "running")
    assert pipeline.status()["error"] is None
    pipeline.close()
    assert pipeline.status()["state"] == "idle"


def test_encoding_cap_and_reconnect_skip_old_previews(rig, monkeypatch):
    pipeline, cameras, _, _ = rig
    now = 10.
    sampled = threading.Event()

    def clock():
        value = now
        sampled.set()
        return value

    monkeypatch.setattr(monitor, "time", SimpleNamespace(perf_counter=clock))
    pipeline.start()
    reader = pipeline.subscribe()
    assert sampled.wait(2)
    for seq in range(1, 6):
        now += .25
        cameras[0].deliver()
        wait_for(lambda expected=seq: pipeline.status()["frame_seq"] == expected)
    latest_seq, _ = pipeline.next_jpeg(reader, 4)
    assert latest_seq == 5 and pipeline.status()["metrics"]["encoded_frames"] == 3
    assert pipeline.status()["metrics"]["detection_fps"] == 4
    pipeline.unsubscribe(reader)
    now += .25
    cameras[0].deliver()
    wait_for(lambda: pipeline.status()["frame_seq"] == 6)
    new_reader = pipeline.subscribe()
    assert pipeline.next_jpeg(new_reader, 0, timeout=0) is None
    now += .25
    cameras[0].deliver()
    assert pipeline.next_jpeg(new_reader, 0)[0] == 7


def test_stalled_prediction_hides_expired_results_and_retains_stop_control(rig, monkeypatch):
    pipeline, cameras, _, _ = rig
    offset = 0.
    monkeypatch.setattr(monitor, "time", SimpleNamespace(perf_counter=lambda: time.perf_counter() + offset))
    predict = monitor.A1Detector.predict
    blocked = threading.Event()
    allow = threading.Event()
    allow.set()

    def predict_when_allowed(detector, image):
        if not allow.is_set():
            blocked.set()
            assert allow.wait(3)
        return predict(detector, image)

    monkeypatch.setattr(monitor.A1Detector, "predict", predict_when_allowed)
    assert pipeline.start()["result_age_s"] is None
    wait_for(lambda: cameras)
    cameras[0].deliver()
    wait_for(lambda: pipeline.status()["frame_seq"] == 1)
    allow.clear()
    cameras[0].deliver()
    try:
        assert blocked.wait(2)
        assert not pipeline.status()["result_stale"] and pipeline.status()["detections"]
        offset += 6
        stale = pipeline.status()
        assert stale["state"] == "running" and stale["result_stale"] and stale["result_age_s"] >= 6
        assert stale["detections"] == [] and stale["metrics"]["processed_frames"] == 1
        assert stale["metrics"]["camera_frames"] == 1 and stale["frame_seq"] == 1
        assert all(stale["metrics"][key] is None for key in
                   ("camera_fps", "detection_fps", "preprocess_ms", "inference_ms",
                    "postprocess_ms", "processing_ms"))
        assert pipeline.start()["session_id"] == 1
        allow.set()
        wait_for(lambda: pipeline.status()["frame_seq"] == 2)
        fresh = pipeline.status()
        assert not fresh["result_stale"] and fresh["result_age_s"] < 1
        assert fresh["detections"] and fresh["metrics"]["inference_ms"] == 2
        allow.clear()
        blocked.clear()
        cameras[0].deliver()
        assert blocked.wait(2)
        offset += 6
        assert pipeline.status()["result_stale"]
        assert pipeline.stop()["state"] == "stopping"
    finally:
        allow.set()
    wait_for(lambda: pipeline.status()["state"] == "idle")
    assert pipeline.status()["result_age_s"] is None


def test_invalid_model_hash_faults_before_camera_access(tmp_path, monkeypatch):
    model = tmp_path / "invalid.rknn"
    model.write_bytes(b"invalid artifact")
    monkeypatch.setattr(monitor, "Camera", lambda *a: pytest.fail("Camera opened before model check"))
    pipeline = monitor.Monitor(model=model)
    pipeline.start()
    wait_for(lambda: pipeline.status()["state"] == "error")
    state = pipeline.status()
    assert "hash" in state["error"] and not state["model"]["verified"]
    assert state["camera"]["state"] == "closed"
    pipeline.close()


def test_failed_release_quarantines_device_and_preserves_capture_error(rig):
    pipeline, cameras, events, _ = rig
    pipeline.start()
    wait_for(lambda: cameras)
    cameras[0].release_error = "Camera worker did not stop"
    cameras[0].latest.fail("Camera read failed")
    wait_for(lambda: pipeline.status()["state"] == "error")
    status = pipeline.start()
    assert status["camera"]["state"] == "release_unconfirmed" and not status["restartable"]
    assert "Camera read failed" in status["error"] and "worker did not stop" in status["error"]
    assert status["session_id"] == len(cameras) == 1 and events[-1] == "model released"
    with pytest.raises(RuntimeError, match="release unconfirmed"):
        pipeline.close()


def test_shutdown_timeout_does_not_claim_idle(rig):
    pipeline, cameras, _, release_camera = rig
    pipeline.start()
    wait_for(lambda: cameras)
    release_camera.clear()
    with pytest.raises(RuntimeError, match="has not released"):
        pipeline.close(timeout=.03)
    assert pipeline.status()["state"] == "stopping"
    release_camera.set()
    wait_for(lambda: pipeline.status()["state"] == "idle")


def test_scaled_preview_places_box_in_resized_coordinates():
    image = np.zeros((900, 1600, 3), np.uint8)
    detection = {"label": "bearing_front", "confidence": .9, "xyxy": [400, 250, 900, 750]}
    data = monitor.encode_preview(image, [detection])
    preview = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert preview.shape == (450, 800, 3)
    blue, green, red = map(int, preview[250, 200])
    assert green > max(blue, red) + 80
    assert detection["xyxy"] == [400, 250, 900, 750]
