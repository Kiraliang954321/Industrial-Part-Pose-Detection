"""Regression tests for V3 motion ownership on the real sketch host simulator."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event, get_ident
from uuid import uuid4

import pytest

from yolo_conveyor.arm_station.service import Service


def command(service, op, **values):
    return service.command({"request_id": uuid4().hex, "op": op, **values})


@contextmanager
def console(path):
    service = Service(path, default_model="bearing_gallery_onnx")
    try:
        yield service
    finally:
        service.close()


def test_original_manual_overlap(tmp_path):
    with console(tmp_path) as service:
        # Use the independent review's ONNX model and the V3 C++ executable.
        heights = []
        original = service.sdk.trace

        def sample(cmd, reply):
            original(cmd, reply)
            if cmd == "STATUS":
                pose = [v or r for v, r in zip(service.last.sent_us, service.model.ref)]
                heights.append(service.model.forward(pose)["tcp_mm"][2])

        with service.lock:
            service.sdk.trace = sample
            command(service, "enable", axis=1)
            command(service, "move", axis=1, target=1066)
            before = service.sdk.status()
            assert (before.moving, before.sent_us[1], before.goal_us[1]) == (
                1,
                1191,
                1066,
            )
            try:
                command(service, "job", case="normal", job_id="manual-overlap")
                accepted = True
            except ValueError:
                accepted = False
            if not accepted:
                # End the operator's still-active manual command before releasing the clock.
                command(service, "halt")
        if accepted:
            service.worker.join(timeout=60)
            assert not service.busy
        result = service.journal.latest()
        floor = service.model.config["camera"]["plane_z_mm"] - 2
        print(
            f"accepted={accepted} job={result['status'] if result else None} "
            f"min_z_mm={min(heights):.12f} below_floor={sum(z < floor for z in heights)}"
        )
        assert not accepted and result is None and min(heights) >= floor


def join_job(service):
    service.worker.join(timeout=60)
    assert not service.busy
    return service.journal.latest()


def raw(service, *commands):
    """Simulate an out-of-band controller change using the real firmware parser."""
    for cmd in commands:
        assert service.sdk.transport.exchange(cmd, 1) == "OK " + cmd.split()[0]


@pytest.mark.parametrize(
    ("op", "pending"), [("play", False), ("job", True), ("play", True)]
)
def test_firmware_must_be_settled_for_handoff(tmp_path, op, pending):
    with console(tmp_path) as service, service.lock:
        command(service, "enable", axis=1)
        if pending:
            # No host-side pending flag -- only a fresh STATUS can see this ARM.
            raw(service, "ARM 1 1066")
        else:
            command(service, "move", axis=1, target=1066)
        before = service.sdk.status()
        with pytest.raises(ValueError, match="active ramp or ARM"):
            command(
                service, op, steps=[service.model.ref], job_id="busy", case="normal"
            )
        assert service.sdk.status() == before
        assert service.journal.latest() is None and service.motion.state == "IDLE"
        command(service, "halt")


def test_automatic_owns_controller_through_vision_and_allows_stable_handoff(tmp_path):
    with console(tmp_path) as service:
        command(service, "enable", axis=1)
        with service.vision_lock:
            command(service, "job", job_id="stable", case="normal")
            assert service.state()["motion_owner"] == "automatic"
            before = service.sdk.status()
            with pytest.raises(ValueError, match="busy or locked"):
                command(service, "move", axis=1, target=1066)
            with pytest.raises(ValueError, match="owned by another"):
                service.sdk.move(1, 1066)
            assert service.sdk.status() == before
        result = join_job(service)
        assert result["status"] == "PASS" and len(result["actions"]) == 4
        assert service.state()["motion_owner"] == "idle"


def test_stop_while_automatic_is_planning(tmp_path, monkeypatch):
    with console(tmp_path) as service:
        entered, resume = Event(), Event()
        plan = service.model.above_plane_path

        def planning(start, targets):
            entered.set()
            assert resume.wait(15)
            return plan(start, targets)

        monkeypatch.setattr(service.model, "above_plane_path", planning)
        try:
            command(service, "job", job_id="concurrent", case="normal")
            assert entered.wait(30)
            command(service, "stop")
        finally:
            resume.set()
        result = join_job(service)
        assert (result["status"], result["reason"]) == ("HOLD", "operator_stopped")
        assert not service.sdk.status().mask
        assert not any(e["message"].startswith("GO →") for e in service.events)


def test_queued_start_cannot_cross_stop(tmp_path):
    with console(tmp_path) as service, ThreadPoolExecutor(1) as pool:
        submitted = Event()

        class WaitingJob(dict):
            def get(self, key, default=None):
                if key == "request_id":
                    submitted.set()
                return super().get(key, default)

        with service.lock:
            pending = pool.submit(
                service.command,
                WaitingJob(
                    op="job", request_id="queued", case="normal", job_id="queued"
                ),
            )
            assert submitted.wait(5)
            command(service, "stop")
        with pytest.raises(ValueError, match="superseded"):
            pending.result(timeout=5)
        assert service.journal.latest() is None and service.sdk.status().mask == 0


def test_planning_snapshot_drift_is_latched_before_first_auto_go(tmp_path, monkeypatch):
    with console(tmp_path) as service:
        command(service, "enable", axis=0)
        plan = service.model.above_plane_path
        injected = False

        def drifting(start, targets):
            nonlocal injected
            path = plan(start, targets)
            if not injected:
                raw(service, "ARM 0 626", "GO", "SIM_TICK 20")
                injected = True
            return path

        monkeypatch.setattr(service.model, "above_plane_path", drifting)
        command(service, "job", job_id="drift", case="normal")
        result = join_job(service)
        assert injected and result["status"] == "UNKNOWN"
        assert "differs from planned" in result["reason"] and service.journal.locked()
        assert (
            service.sdk.status().sent_us[0] == 626 and service.sdk.status().moving == -1
        )
        # Only the initial manual enable passed through the SDK's GO path.
        assert sum(e["message"].startswith("GO →") for e in service.events) == 1


def test_runtime_tcp_violation_halts_before_next_action(tmp_path):
    with console(tmp_path) as service:
        command(service, "enable", axis=1)
        trace = service.sdk.trace
        traffic = []

        def perturb(cmd, reply):
            trace(cmd, reply)
            traffic.append(cmd)
            if cmd == "SIM_TICK 20" and "injected" not in traffic:
                raw(service, "HALT", "ARM 1 1066", "GO", "SIM_TICK 1000")
                traffic.append("injected")

        service.sdk.trace = perturb
        command(service, "job", job_id="unsafe", case="normal")
        result = join_job(service)
        assert "injected" in traffic and result["status"] == "UNKNOWN"
        assert "TCP below simulated floor" in result["reason"]
        assert [a["status"] for a in result["actions"]] == ["UNKNOWN"]
        assert "HALT" in traffic and "GO" not in traffic[traffic.index("injected") :]
        state = service.state()
        assert state["status"]["moving"] == -1 and state["locked"]
        assert state["preview"]["tcp_mm"][2] < state["tcp_floor_mm"]
        print(
            f"injected_min_z_mm={state['preview']['tcp_mm'][2]:.12f} "
            f"job={result['status']} phase={result['phase']} actions={len(result['actions'])}"
        )
        assert not result["physical_completed"]
        with pytest.raises(ValueError, match="locked"):
            command(service, "job", job_id="retry", case="normal")


def test_paused_sequence_retains_ownership(tmp_path):
    with console(tmp_path) as service, service.lock:
        command(service, "play", steps=[service.model.ref])
        command(service, "halt")
        assert service.state()["motion_owner"] == "sequence"
        with pytest.raises(ValueError, match="sequence owns"):
            command(service, "job", case="normal", job_id="intruder")
        with pytest.raises(ValueError, match="owned by another"):
            service.sdk.move(0, 625)
        command(service, "resume")
        command(service, "stop")
        assert service.state()["motion_owner"] == "idle"


def test_paused_sequence_survives_background_ticker(tmp_path, monkeypatch):
    with console(tmp_path) as service:
        paused_tick, finished = Event(), Event()
        trace = service.sdk.trace

        def watch(cmd, reply):
            trace(cmd, reply)
            if (
                cmd == "STATUS"
                and service.motion.state == "PAUSED"
                and service.ticker.ident == get_ident()
            ):
                paused_tick.set()

        service.sdk.trace = watch

        def watch_tick(ms):
            result = tick(ms)
            if result == "COMPLETED":
                finished.set()
            return result

        with service.lock:
            command(service, "enable", axis=0)
            command(service, "play", steps=[service.model.ref])
            tick = service.motion.tick
            monkeypatch.setattr(service.motion, "tick", watch_tick)
            command(service, "halt")
            held = service.sdk.status()
        assert paused_tick.wait(3)
        assert not service.sdk.closed and service.sdk.status() == held
        command(service, "halt")
        command(service, "resume")
        assert finished.wait(5)
        assert service.sdk.status().sent_us == service.model.ref


def test_settled_but_below_floor_is_not_a_safe_start(tmp_path):
    with console(tmp_path) as service, service.lock:
        command(service, "enable", axis=1)
        command(service, "move", axis=1, target=1066)
        service.sdk.advance(1000)
        assert service.sdk.status().moving == -1
        for op in ("job", "play"):
            with pytest.raises(ValueError, match="TCP below simulated floor"):
                command(
                    service, op, job_id="low", case="normal", steps=[service.model.ref]
                )
        assert service.journal.latest() is None and service.sdk.motion_owner is None


def test_drift_during_final_camera_read_prevents_pass(tmp_path, monkeypatch):
    with console(tmp_path) as service:
        reader = service.reader("station")
        observe = reader.observe
        calls = 0

        def perturb(images):
            nonlocal calls
            rows = observe(images)
            calls += 1
            if calls == 3:
                raw(service, "ARM 1 1066", "GO", "SIM_TICK 2000")
            return rows

        monkeypatch.setattr(reader, "observe", perturb)
        command(service, "job", job_id="final", case="normal")
        result = join_job(service)
        assert calls == 3 and result["observations"][-1]["face"] == "front"
        assert result["status"] == "UNKNOWN" and result["states"][-1] == "HOLD"
        assert (
            "TCP below simulated floor" in result["reason"] and service.journal.locked()
        )


def test_stop_does_not_wait_for_sequence_planning(tmp_path, monkeypatch):
    with console(tmp_path) as service, ThreadPoolExecutor(2) as pool:
        entered, finish = Event(), Event()
        plan = service.model.above_plane_path

        def barrier(start, targets):
            entered.set()
            assert finish.wait(8)
            return plan(start, targets)

        monkeypatch.setattr(service.model, "above_plane_path", barrier)
        play = pool.submit(command, service, "play", steps=[service.model.ref])
        try:
            assert entered.wait(3)
            assert pool.submit(command, service, "stop").result(timeout=3)["accepted"]
        finally:
            finish.set()
        with pytest.raises(ValueError, match="operator_stopped"):
            play.result(timeout=3)
        assert not service.sdk.status().mask and not service.sdk.motion_owner
        assert not any(e["message"].startswith("GO →") for e in service.events)


def test_out_of_profile_firmware_pulses_leave_status_and_stop_available(tmp_path):
    with console(tmp_path) as service, service.lock:
        raw(service, "PING", "RANGE 1 650 1400 700", "ARM 1 700", "GO")
        s = service.state()
        assert s["preview"] is None and s["status"]["sent_us"][1] == 700
        with pytest.raises(ValueError):
            command(service, "play", steps=[service.model.ref])
        command(service, "stop")
        assert service.state()["preview"] is not None


def test_visual_rejection_does_not_release_unexpected_ramp(tmp_path, monkeypatch):
    with console(tmp_path) as service:
        command(service, "enable", axis=1)
        reader = service.reader("station")
        observe = reader.observe

        def drift(images):
            raw(service, "ARM 1 1066", "GO")
            return observe(images)

        monkeypatch.setattr(reader, "observe", drift)
        command(service, "job", job_id="reject", case="wrong_part")
        result = join_job(service)
        assert result["observations"][0]["reason"] == "ring_geometry"
        assert result["actions"] == [] and result["status"] == "UNKNOWN"
        assert service.sdk.status().moving == -1 and service.journal.locked()


def test_explicit_new_request_after_completed_stop_can_start(tmp_path):
    with console(tmp_path) as service:
        for _ in range(3):
            command(service, "stop")
            command(service, "enable", axis=0)
            assert service.sdk.status().mask == 1
