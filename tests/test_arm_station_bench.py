"""Supervised bench tests. No test enumerates or opens physical host ports."""

import time
from contextlib import contextmanager
from itertools import count
from uuid import uuid4

import pytest

from yolo_conveyor.arm_station.calibration import (
    FACTORY,
    FACTORY_FLASH,
    HARD,
    INITIAL,
    PINS,
    new_calibration,
)
from yolo_conveyor.arm_station.service import Service
from yolo_conveyor.arm_station.transport import Simulator

OWNER = "a" * 40
OTHER = "b" * 40
ORDERS = count(1)


class SketchSerial:
    """pySerial boundary backed by the actual C++ controller advancing on wall time."""

    def __init__(self, **options):
        self.sim = Simulator()
        self.reply = b"READY NANO_ARM_CONTROL V3 IDLE\n"
        self.last = time.monotonic()
        self.traffic = []
        self.lose = None
        self.unplug = False
        self.bad_info = False
        self.closed = False

    def write(self, data):
        cmd = data.decode().strip()
        self.traffic.append(cmd)
        if self.unplug:
            raise OSError("设备已拔出")
        assert not cmd.startswith("SIM_TICK")
        now = time.monotonic()
        ms = int((now - self.last) * 1000)
        self.sim.exchange(f"SIM_TICK {min(10000, ms)}", 1)
        self.last += ms / 1000
        reply = self.sim.exchange(cmd, 1)
        if self.bad_info and cmd == "INFO":
            reply = "OK unrelated board"
        self.reply = (reply + "\n").encode() if cmd != self.lose else b""
        return len(data)

    def read_until(self, end, size):
        return self.reply

    def close(self):
        self.closed = True
        self.sim.close()


@contextmanager
def bench(path, monkeypatch):
    import serial

    service = Service(path)
    wires = []

    def create(**opts):
        wire = SketchSerial(**opts)
        wires.append(wire)
        return wire

    monkeypatch.setattr(serial, "Serial", create)
    service.bench.ports = lambda: [{"port": "TEST9", "name": "V3 test adapter"}]
    try:
        yield service, wires
    finally:
        service.close()


def call(service, op, client=OWNER, **data):
    b = service.bench.snapshot(client)
    return service.bench_command(
        {
            "op": op,
            "session": b["session"],
            "barrier": b["barrier"],
            "order": next(ORDERS),
            "ticket": b["ticket"],
            "request_id": uuid4().hex,
            **data,
        },
        client,
    )


def connect(service, mode="HARDWARE", **overrides):
    values = {
        "mode": mode,
        "port": "TEST9",
        "supported": True,
        "unpowered": True,
        "supervised": True,
    }
    return call(service, "connect", **{**values, **overrides})


def ready(service):
    call(service, "ready", supported=True, supervised=True, power_checked=True)


RANGE_CHECKS = {"mechanical_checked": True, "released_checked": True, "supervised": True}


def full_ranges():
    return [[lo, hi, INITIAL[i][2]] for i, (lo, hi) in enumerate(HARD)]


def test_debug_full_travel_on_six_axes_preserves_calibration(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, wires):
        connect(svc)
        ready(svc)
        cal = fixture_cal(svc.bench.snapshot())
        call(svc, "import", data=cal)
        for i in range(6):
            call(svc, "apply", axis=i, observed=True)
        files = [svc.bench.settings.path / f for f in ("calibration.json", "verified-windows.json")]
        before = [f.read_bytes() for f in files]
        wire = wires[0]
        start = len(wire.traffic)
        rows = full_ranges()
        rows[0][2] = 950
        call(svc, "apply_debug", ranges=rows, **RANGE_CHECKS)
        commands = wire.traffic[start:]
        assert [c for c in commands if c not in ("STATUS", "PING")] == [
            f"RANGE {i} {lo} {hi} {ref}" for i, (lo, hi, ref) in enumerate(rows)
        ]
        state = svc.bench.snapshot()
        assert state["status"]["mask"] == 0 and state["status"]["sent_us"] == (0,) * 6
        assert not state["applied"] and not state["permits"] and state["vision_gate"] == "CLOSED"
        assert [f.read_bytes() for f in files] == before
        call(svc, "capacity", count=6, load_checked=True)
        call(svc, "speed", speed=5)
        for i, (_lo, _hi, ref) in enumerate(rows):
            call(svc, "enable", axis=i)
            assert svc.bench.last.sent_us[i] == ref
        for i, (lo, hi, _ref) in enumerate(rows):
            for target in (lo - 1, hi + 1):
                with pytest.raises(ValueError):
                    call(svc, "move", axis=i, target=target)
            for target in (hi, lo):
                call(svc, "move", axis=i, target=target)
                with svc.bench.lock:
                    assert wire.sim.exchange("SIM_TICK 3100", 1) == "OK SIM_TICK"
                    call(svc, "inspect")
                    assert svc.bench.last.sent_us[i] == target and svc.bench.last.mask == 63
        for kind in ("pose", "sequence", "cartesian"):
            with pytest.raises(ValueError):
                call(svc, "permit", kind=kind, path_checked=True, supervised=True)


def test_debug_profile_restore_after_stop_and_reconnect(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, wires):
        connect(svc)
        rows = full_ranges()
        call(svc, "save_debug", ranges=rows)
        assert not any(c.startswith("RANGE ") for c in wires[0].traffic)
        ready(svc)
        with pytest.raises(ValueError, match="没有已确认"):
            call(svc, "restore_debug", **RANGE_CHECKS)
        call(svc, "apply_debug", ranges=rows, **RANGE_CHECKS)
        other = [list(r) for r in INITIAL]
        call(svc, "save_debug", ranges=other)
        call(svc, "stop")
        for reconnect in (False, True):
            if reconnect:
                call(svc, "disconnect")
                connect(svc)
            assert svc.bench.last.low == tuple(r[0] for r in INITIAL)
            assert not svc.bench.ready
            with pytest.raises(ValueError):
                call(svc, "restore_debug", **RANGE_CHECKS)
            ready(svc)
            call(svc, "restore_debug", **RANGE_CHECKS)
            status = svc.bench.last
            assert list(zip(status.low, status.high, status.ref)) == list(map(tuple, rows))
            assert status.mask == status.armed == 0 and status.moving == -1
            assert svc.bench.settings.debug == {"confirmed": rows, "draft": other}
        assert not any(c == "GO" or c.startswith("ARM ") for w in wires for c in w.traffic)
        for connection in ({"device_label": "another arm"}, {"mode": "REHEARSAL"}):
            call(svc, "disconnect")
            connect(svc, **connection)
            assert svc.bench.settings.debug == {"confirmed": None, "draft": None}


def test_debug_batch_preflight_rejects_before_any_range(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, wires):
        connect(svc)
        ready(svc)
        rows = full_ranges()
        invalid_gripper = [
            [699, 1290, 896], [700, 1291, 896], [900, 900, 900], [700, 900, 901],
            [True, 900, 850], [700, 900, 850.5], [700, 900],
        ]
        invalid_batches = [rows[:-1], rows + [rows[-1]]]
        invalid_batches.extend([*rows[:-1], last] for last in invalid_gripper)
        for bad in invalid_batches:
            with pytest.raises(ValueError):
                call(svc, "apply_debug", ranges=bad, **RANGE_CHECKS)
        for key in RANGE_CHECKS:
            with pytest.raises(ValueError):
                call(svc, "apply_debug", ranges=rows, **{**RANGE_CHECKS, key: False})
        with pytest.raises(ValueError):
            call(svc, "apply_debug", client=OTHER, ranges=rows, **RANGE_CHECKS)
        call(svc, "enable", axis=0)
        with pytest.raises(ValueError, match="释放"):
            call(svc, "apply_debug", ranges=rows, **RANGE_CHECKS)
        call(svc, "jog", axis=0, direction=1, step=5, jog_id="held")
        with pytest.raises(ValueError, match="owned"):
            call(svc, "apply_debug", ranges=rows, **RANGE_CHECKS)
        assert not any(c.startswith("RANGE ") for c in wires[0].traffic)
        assert not svc.bench.settings.debug_file.exists()


@pytest.mark.parametrize("fault", ["lost_ack", "wrong_readback", "expired"])
def test_debug_interrupted_batch_keeps_last_confirmed(tmp_path, monkeypatch, fault):
    with bench(tmp_path, monkeypatch) as (svc, wires):
        connect(svc)
        ready(svc)
        original = [list(r) for r in INITIAL]
        call(svc, "apply_debug", ranges=original, **RANGE_CHECKS)
        rows = full_ranges()
        wire = wires[0]
        cmd = "RANGE 2 650 1400 983"
        trace = svc.bench.sdk.trace

        def inject(command, reply):
            trace(command, reply)
            if command == cmd and fault == "wrong_readback":
                assert wire.sim.exchange("RANGE 2 651 1400 983", 1) == "OK RANGE"
            if command == cmd and fault == "expired":
                svc.bench.request_until = time.monotonic() - 1

        svc.bench.sdk.trace = inject
        if fault == "lost_ack":
            wire.lose = cmd
        start = len(wire.traffic)
        with pytest.raises(ValueError if fault == "expired" else OSError):
            call(svc, "apply_debug", ranges=rows, **RANGE_CHECKS)
        assert len([c for c in wire.traffic[start:] if c.startswith("RANGE ")]) == 3
        assert not any(c == "GO" or c.startswith("ARM ") for c in wire.traffic)
        assert svc.bench.settings.debug["confirmed"] == original
        if fault == "expired":
            assert svc.bench.phase == "CONNECTED" and not svc.bench.ready
            assert svc.bench.last.low == tuple(r[0] for r in INITIAL)
            call(svc, "disconnect")
        else:
            assert svc.bench.phase == "UNKNOWN" and not svc.bench.sdk
        connect(svc)
        assert svc.bench.settings.debug["confirmed"] == original


def wait_for(service, expr, seconds=5):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        state = service.bench.snapshot(OWNER)
        if expr(state):
            return state
        call(service, "presence")
        time.sleep(0.035)
    raise AssertionError(service.bench.snapshot(OWNER))


def fixture_cal(s):
    data = new_calibration(s["mode"], s["calibration"]["device"])
    for i, r in enumerate(data["axes"]):
        lo, hi, ref = INITIAL[i]
        slope = [0.3, 0.26, -0.30, 0.30, 0.9, 0.1][i]
        base = [0, 35, -70, 35, 0, 20][i]
        r.update(
            points=[[lo, base + (lo - ref) * slope], [hi, base + (hi - ref) * slope]],
            zero_us=ref,
            zero_deg=base,
        )
    data["geometry"] = {
        "chain": "yaw-pitch-pitch-pitch-roll",
        "confirmed": True,
        "base_height_mm": 60,
        "floor_mm": 60,
        "links_mm": [95, 90, 52],
    }
    return data


def calibrated(service):
    s = service.bench.snapshot(OWNER)
    call(service, "import", data=fixture_cal(s))
    for i in range(6):
        call(service, "apply", axis=i, observed=True)
    call(service, "capacity", count=6, load_checked=True)
    for i in range(6):
        call(service, "enable", axis=i)


def test_explicit_connect_ownership_and_mode_isolation(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, wires):
        assert svc.state()["mode"] == "SIMULATOR" and not wires
        with pytest.raises(ValueError):
            connect(svc, unpowered=False)
        assert not wires
        with pytest.raises(ValueError):
            connect(svc, port="MISSING")
        connect(svc)
        assert all(cmd in ("INFO", "STATUS") for cmd in wires[-1].traffic)
        assert svc.state(OWNER)["physical_connected"]
        assert not svc.state(OTHER)["bench"]["owned"]
        with pytest.raises(ValueError):
            call(svc, "enable", axis=0)
        with pytest.raises(ValueError):
            call(
                svc,
                "ready",
                client=OTHER,
                supported=True,
                supervised=True,
                power_checked=True,
            )
        with pytest.raises(ValueError):
            svc.command(
                {"op": "job", "case": "normal", "request_id": "fake", "job_id": "fake"}
            )
        call(svc, "inspect")
        call(svc, "halt")
        call(svc, "stop")
        cal = svc.bench.settings.cal
        call(svc, "leave")
        connect(svc, "REHEARSAL")
        with pytest.raises(ValueError, match="不匹配"):
            call(svc, "import", data=cal)
        call(svc, "leave")
        assert svc.state()["mode"] == "SIMULATOR" and len(wires) == 1


def test_port_busy_identity_and_unplug(tmp_path, monkeypatch):
    import serial

    with bench(tmp_path, monkeypatch) as (svc, wires):
        original = serial.Serial

        def busy(**opts):
            raise PermissionError("port occupied")

        monkeypatch.setattr(serial, "Serial", busy)
        with pytest.raises(PermissionError):
            connect(svc)
        assert "occupied" in svc.bench.error

        def wrong(**opts):
            w = original(**opts)
            w.bad_info = True
            return w

        monkeypatch.setattr(serial, "Serial", wrong)
        with pytest.raises(OSError):
            connect(svc)
        assert wires[-1].closed
        monkeypatch.setattr(serial, "Serial", original)
        connect(svc)
        wires[-1].unplug = True
        until = time.monotonic() + 2
        while svc.bench.phase == "CONNECTED" and time.monotonic() < until:
            time.sleep(0.02)
        assert svc.bench.phase == "UNKNOWN" and svc.bench.sdk is None
        assert "拔出" in svc.bench.error
        connect(svc)
        assert not svc.bench.ready and svc.bench.last.mask == 0


def test_all_channels_capacity_speed_and_release(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, _w):
        connect(svc)
        ready(svc)
        assert svc.bench.last.cap == 1
        call(svc, "enable", axis=0)
        with pytest.raises(ValueError):
            call(svc, "enable", axis=1)
        call(svc, "release", axis=0)
        with pytest.raises(ValueError):
            call(svc, "capacity", count=6)
        call(svc, "capacity", count=6, load_checked=True)
        call(svc, "speed", speed=5)
        for i in range(6):
            call(svc, "enable", axis=i)
        for i in range(6):
            target = INITIAL[i][2] + 9
            call(svc, "move", axis=i, target=target)
            s = wait_for(svc, lambda b: b["status"]["moving"] == -1)
            assert s["status"]["sent_us"][i] == target and s["status"]["mask"] == 63
        with pytest.raises(ValueError):
            call(svc, "capacity", count=1)
        for i in reversed(range(6)):
            call(svc, "release", axis=i)
        call(svc, "stop")
        assert svc.bench.last.cap == 1 and not svc.bench.ready


def test_continuous_jog_release_expiry_heartbeat_and_lost_owner(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, w):
        connect(svc)
        ready(svc)
        call(svc, "enable", axis=1)
        call(svc, "jog", axis=1, direction=1, step=8, jog_id="press")
        start = time.monotonic()
        while time.monotonic() - start < 0.85:
            call(svc, "presence", jog_id="press")
            time.sleep(0.06)
        assert (
            svc.bench.last.sent_us[1] > INITIAL[1][2] + 8
            and w[0].traffic.count("GO") >= 3
        )
        with pytest.raises(ValueError):
            call(svc, "move", axis=1, target=1200)
        call(svc, "halt")
        pos = svc.bench.last.sent_us
        time.sleep(0.18)
        assert svc.bench.last.sent_us == pos
        call(svc, "jog", axis=1, direction=-1, step=4, jog_id="lost-pointer")
        ended = wait_for(svc, lambda b: b["operation"] is None)
        assert ended["status"]["moving"] == -1
        pings = w[0].traffic.count("PING")
        time.sleep(0.65)
        assert w[0].traffic.count("PING") > pings
        svc.bench.present_until = time.monotonic() - 0.1
        time.sleep(0.2)
        assert not svc.bench.sdk and "STOP" in w[0].traffic and w[0].closed


def test_unknown_go_is_not_retried(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, w):
        connect(svc)
        ready(svc)
        w[0].lose = "GO"
        with pytest.raises(OSError):
            call(svc, "enable", axis=0, request_id="once")
        assert svc.bench.phase == "UNKNOWN" and w[0].traffic.count("GO") == 1
        with pytest.raises(ValueError):
            call(svc, "enable", axis=0, request_id="once")
        assert w[0].traffic.count("GO") == 1


def test_stale_order_ticket_and_expiry_after_arm(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, w):
        connect(svc)
        ready(svc)
        call(svc, "enable", axis=0)
        old = next(ORDERS)
        call(svc, "move", axis=0, target=626)
        wait_for(svc, lambda b: b["status"]["moving"] == -1)
        with pytest.raises(ValueError, match="乱序"):
            call(svc, "move", axis=0, target=624, order=old)
        with pytest.raises(ValueError, match="过期"):
            call(svc, "move", axis=0, target=624, ticket="expired")
        before = w[0].traffic.count("GO")
        trace = svc.bench.sdk.trace

        def expire(cmd, reply):
            trace(cmd, reply)
            if cmd.startswith("ARM "):
                svc.bench.present_until = time.monotonic() - 0.1

        svc.bench.sdk.trace = expire
        with pytest.raises(ValueError, match="GO 前"):
            call(svc, "move", axis=0, target=627)
        assert w[0].traffic.count("GO") == before and "HALT" in w[0].traffic


def test_stop_checks_full_reset_before_next_enable(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, w):
        connect(svc)
        ready(svc)
        trace = svc.bench.sdk.trace

        def perturb(cmd, reply):
            trace(cmd, reply)
            if cmd == "STOP":
                assert w[0].sim.exchange("PING", 1) == "OK PING"
                assert w[0].sim.exchange("LIMIT 6", 1) == "OK LIMIT"

        svc.bench.sdk.trace = perturb
        with pytest.raises(OSError, match="完整默认状态"):
            call(svc, "stop")
        assert svc.bench.phase == "UNKNOWN" and svc.bench.sdk is None


def test_ik_rejects_quantized_wrong_orientation():
    from yolo_conveyor.arm_station.calibration import CalibratedChain

    cal = fixture_cal({"mode": "REHEARSAL", "calibration": {"device": "fixture"}})
    lo, hi, ref = INITIAL[4]
    cal["axes"][4].update(
        points=[[lo, -101], [ref - 1, -100], [ref, 100], [hi, 101]],
        zero_us=ref,
        zero_deg=100,
    )
    chain = CalibratedChain(cal)
    pose = chain.forward(chain.ref)
    with pytest.raises(ValueError):
        chain.inverse(pose["tcp_mm"], pitch_deg=pose["pitch_deg"], roll_deg=45)


def test_replayed_presence_cannot_extend_lease(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, _):
        connect(svc)
        ready(svc)
        order = next(ORDERS)
        call(svc, "presence", order=order)
        end = svc.bench.present_until
        with pytest.raises(ValueError, match="乱序"):
            call(svc, "presence", order=order)
        assert svc.bench.present_until == end


def test_stop_arriving_between_arm_and_go_preempts_motion(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    with bench(tmp_path, monkeypatch) as (svc, wires), ThreadPoolExecutor(2) as pool:
        connect(svc)
        ready(svc)
        s = svc.bench.snapshot(OWNER)
        stop = {
            "op": "stop",
            "request_id": "priority-stop",
            "session": s["session"],
            "barrier": s["barrier"],
        }
        armed, proceed = Event(), Event()
        trace = svc.bench.sdk.trace

        def pause_after_authorize(cmd, reply):
            trace(cmd, reply)
            if cmd.startswith("ARM "):
                armed.set()
                assert proceed.wait(5)

        svc.bench.sdk.trace = pause_after_authorize
        move = pool.submit(call, svc, "enable", axis=0)
        try:
            assert armed.wait(3)
            stopping = pool.submit(svc.bench_command, stop, OWNER)
            until = time.monotonic() + 2
            while not svc.bench.pending_stops and time.monotonic() < until:
                time.sleep(0.005)
            assert svc.bench.pending_stops
        finally:
            proceed.set()
        with pytest.raises(ValueError, match="GO 前"):
            move.result(3)
        assert stopping.result(3)["accepted"] and "GO" not in wires[0].traffic
        assert svc.bench.last.mask == 0 and svc.bench.last.cap == 1


def test_ps_factory_measurement_files_and_range_expansion(tmp_path, monkeypatch):
    with bench(tmp_path, monkeypatch) as (svc, _w):
        connect(svc)
        ready(svc)
        original = {
            "factory_flash_sha256": FACTORY_FLASH,
            "rows": [
                {
                    "pin": p,
                    "map_min_us": lo,
                    "map_max_us": hi,
                    "home_command_us": INITIAL[i][2],
                }
                for i, (p, (lo, hi)) in enumerate(zip(PINS, FACTORY))
            ],
        }
        call(svc, "import", data=original)
        assert svc.bench.settings.cal["axes"][0]["lo_us"] == 544
        ps = {
            "schema": "arm_control_v3",
            "mode": "hardware",
            "profiles": [
                {
                    "axis": 0,
                    "lo_us": 623,
                    "hi_us": 628,
                    "ref_us": 625,
                    "reverse_jog": True,
                    "source": "operator_confirmed",
                }
            ],
        }
        call(svc, "import", data=ps)
        call(svc, "apply", axis=0, observed=True)
        call(svc, "enable", axis=0)
        call(svc, "jog", axis=0, step=1, direction=1, jog_id="rev")
        wait_for(svc, lambda b: b["operation"] is None)
        assert svc.bench.last.sent_us[0] == 623
        call(svc, "measure", axis=0, value=-2, observed=True)
        call(svc, "zero_here", axis=0, value=0, observed=True)
        call(svc, "widen", axis=0, side=0, observed=True)
        assert svc.bench.last.low[0] == 598
        call(svc, "move", axis=0, target=628)
        wait_for(svc, lambda b: b["status"]["moving"] == -1)
        call(svc, "measure", axis=0, value=3, observed=True)
        call(svc, "widen", axis=0, side=1, observed=True)
        assert svc.bench.last.high[0] == 653
        call(svc, "release", axis=0)
        exported = call(svc, "export")["data"]
        assert exported["records"] and exported["calibration"]["axes"][0]["points"] == [
            [623, -2],
            [628, 3],
        ]
        call(svc, "disconnect")
        connect(svc)
        assert (
            svc.bench.settings.cal == exported["calibration"]
            and not svc.bench.settings.applied
        )
        call(svc, "defaults", confirmed=True)
        assert not svc.bench.settings.cal["axes"][0]["points"]


@pytest.mark.parametrize("kind", ["pose", "sequence", "cartesian"])
def test_calibrated_supervised_execution(tmp_path, monkeypatch, kind):
    with bench(tmp_path, monkeypatch) as (svc, _w):
        connect(svc)
        ready(svc)
        ref = [v[2] for v in INITIAL]
        with pytest.raises(ValueError):
            call(svc, kind, pose=ref, steps=[ref], supervised=True)
        calibrated(svc)
        with pytest.raises(ValueError):
            call(svc, kind, pose=ref, steps=[ref], supervised=True)
        call(svc, "permit", kind=kind, supervised=True, path_checked=True)
        targets = [ref[0] + 45, *ref[1:]]
        call(svc, "capture_pose", name="reference")
        call(svc, "save_pose", name="offset", pose=targets)
        call(svc, "save_sequence", name="return", steps=[targets, ref])
        fk = svc.bench.chain().forward(targets)
        call(
            svc,
            kind,
            supervised=True,
            pose=targets,
            steps=[targets, ref],
            xyz=fk["tcp_mm"],
            pitch=fk["pitch_deg"],
            roll=fk["roll_deg"],
        )
        wait_for(svc, lambda b: b["status"]["moving"] != -1)
        with pytest.raises(ValueError):
            call(svc, "move", axis=0, target=625)
        with pytest.raises(ValueError):
            call(svc, "resume", client=OTHER, supervised=True)
        call(svc, "halt")
        pos = svc.bench.last.sent_us
        time.sleep(0.15)
        assert svc.bench.result == "PAUSED" and svc.bench.last.sent_us == pos
        call(svc, "resume", supervised=True)
        end = wait_for(svc, lambda b: b["result"] == "OUTPUT_SETTLED")
        assert list(end["status"]["sent_us"]) == (
            ref if kind == "sequence" else targets
        )
        assert (
            end["physical_completed"] is False
            and end["preview"]["measured_deg"] is None
        )
        assert end["estimated"][5] == 20
        call(svc, "stop")
        assert not svc.bench.permits and not svc.bench.settings.applied
        call(svc, "disconnect")
        connect(svc)
        assert svc.bench.settings.library["sequences"]["return"] == [targets, ref]
