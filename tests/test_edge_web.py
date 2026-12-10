from fastapi.testclient import TestClient

from yolo_conveyor.edge_runtime.monitor import Monitor
from yolo_conveyor.edge_runtime.web import create_app


def test_reader_endpoints_never_start_hardware():
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        page = client.get("/")
        assert page.status_code == 200 and "实时检测监控" in page.text
        assert page.headers["Cache-Control"] == "no-store"
        assert client.get("/stream.mjpg").status_code == 409
        assert client.post("/api/start").status_code == 403
        assert client.post("/api/start", headers={"Origin": "http://example.org",
                           "X-Monitor-Control": "1"}).status_code == 403
        assert client.get("/api/status", headers={"host": "external.test"}).status_code == 400
        state = client.get("/api/status").json()
        assert (state["state"], state["session_id"], state["stream_clients"]) == ("idle", 0, 0)
        assert state["physical_gate"] == "CLOSED" and state["camera"]["state"] == "closed"
        assert "cpu_percent" in state["device"]


def test_http_controls_surface_model_failure(tmp_path):
    monitor = Monitor(model=tmp_path / "missing.rknn")
    with TestClient(create_app(monitor), base_url="http://localhost:1234") as client:
        headers = {"Origin": "http://localhost:1234", "X-Monitor-Control": "1"}
        response = client.post("/api/start", headers=headers)
        assert response.status_code == 200 and response.json()["session_id"] == 1
        monitor.close()  # Wait for the worker's error and release without opening a camera.
        state = client.get("/api/status").json()
        assert state["state"] == "error" and "missing.rknn" in state["error"]
        assert not state["model"]["verified"] and state["camera"]["state"] == "closed"
        assert client.post("/api/stop", headers=headers).status_code == 200
        assert client.post("/api/start", headers=headers).status_code == 409


def test_mjpeg_framing_and_unsubscribe():
    class OneFrame(Monitor):
        released = False

        def subscribe(self):
            return 8

        def next_jpeg(self, token, seq):
            assert token == 8
            if seq == 0:
                return 7, b"jpeg"
            assert seq == 7
            raise StopIteration

        def unsubscribe(self, token):
            assert token == 8
            self.released = True

    monitor = OneFrame()
    with TestClient(create_app(monitor), base_url="http://127.0.0.1") as client:
        response = client.get("/stream.mjpg")
        assert response.headers["content-type"] == "multipart/x-mixed-replace; boundary=frame"
        assert response.content == (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 4\r\n"
                                    b"X-Frame-Seq: 7\r\n\r\njpeg\r\n--frame--\r\n")
        assert monitor.released
