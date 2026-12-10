import pytest

from yolo_conveyor.arm_station.sdk import Controller, parse_status


def test_ramp_halt_stop_and_lease():
    with Controller() as arm:
        s = arm.status()
        assert not s.mask and s.measured_deg is None
        arm.ping()
        arm.calibrate(0, 550, 800, 625)
        arm.capacity(2)
        arm.speed(5)
        arm.move(0, 625)
        arm.move(0, 700)
        arm.advance(20)
        assert arm.status().sent_us[0] == 630 and arm.status().goal_us[0] == 700
        arm.halt()
        assert arm.status().goal_us[0] == 630
        arm.move(0, 800)
        arm.advance(1000)
        arm.widen(0, 1)
        assert arm.status().high[0] == 825
        arm.release(0)
        arm.move(0, 625)
        arm.advance(4000)
        s = arm.status()
        assert (s.mask, s.cap, s.high[0]) == (0, 1, 740)
        arm.stop()


def test_authorization_expiry_and_boundaries():
    with Controller() as arm:
        arm.ping()
        for axis, value in [(6, 625), (0, 549), (0, 700), (0, True)]:
            with pytest.raises(ValueError):
                arm.move(axis, value)
        arm.authorize(0, 625)
        arm.advance(2000)
        with pytest.raises(OSError, match="NOT_ARMED"):
            arm.go()
        assert arm.closed


def test_lost_go_ack_is_never_replayed():
    from yolo_conveyor.arm_station.transport import Simulator

    wire = Simulator()
    calls = []
    exchange = wire.exchange

    def lossy(command, timeout):
        calls.append(command)
        reply = exchange(command, timeout)
        if command == "GO":
            raise TimeoutError("lost reply")
        return reply

    wire.exchange = lossy
    with Controller(wire) as arm:
        arm.ping()
        with pytest.raises(TimeoutError):
            arm.move(0, 625)
        with pytest.raises(OSError, match="session closed"):
            arm.move(0, 625)
    assert calls.count("GO") == 1
    with Controller() as recovered:
        assert recovered.status().mask == 0


def test_reject_inconsistent_status():
    with Controller() as arm:
        line = arm.transport.exchange("STATUS", 1)
    for invalid in (
        line + " junk",
        line.replace("MASK 0", "MASK 99"),
        line.replace("POS 0", "POS 625"),
        line.replace("MOV -1", "MOV 1"),
    ):
        with pytest.raises(OSError):
            parse_status(invalid)


def test_cannot_consume_authorization_from_another_session():
    from yolo_conveyor.arm_station.transport import Simulator

    wire = Simulator()
    wire.exchange("PING", 1)
    wire.exchange("ARM 0 625", 1)
    with pytest.raises(OSError, match="not idle"):
        Controller(wire)
    with Controller() as arm:
        arm.ping()
        arm.authorize(0, 625)
        arm.halt()
        with pytest.raises(ValueError, match="no authorization"):
            arm.go()


def test_serial_adapter_with_in_memory_endpoint(monkeypatch):
    import sys
    from types import SimpleNamespace

    from yolo_conveyor.arm_station.transport import SerialTransport

    class Port:
        def __init__(self, **options):
            self.options = options
            self.closed = False
            self.replies = [b"READY NANO_ARM_CONTROL V3 IDLE\r\n", b"OK PING\n", b"OK"]
            self.sent = []

        def read_until(self, end, size):
            return self.replies.pop(0)

        def write(self, raw):
            self.sent.append(raw)
            return len(raw)

        def close(self):
            self.closed = True

    monkeypatch.setitem(sys.modules, "serial", SimpleNamespace(Serial=Port))
    with pytest.raises(ValueError):
        SerialTransport("test")
    wire = SerialTransport("test", supported_and_unpowered=True)
    assert (
        wire.port.options["baudrate"] == 115200
        and wire.exchange("PING", 0.1) == "OK PING"
    )
    with pytest.raises(OSError, match="incomplete"):
        wire.exchange("STATUS", 0.1)
    assert wire.port.sent == [b"PING\n", b"STATUS\n"]
    wire.close()
    assert wire.port.closed
