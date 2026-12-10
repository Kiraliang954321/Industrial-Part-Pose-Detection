"""V3 SDK. POS is the pulse requested from Servo, never measured joint position."""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass

from .transport import Simulator, Transport, deadline

HARD = ((544, 1200), (650, 1400), (650, 1400), (650, 1400), (800, 1290), (700, 1290))
SIX = r"((?:[0-9]{1,4} ){5}[0-9]{1,4})"
STATUS = re.compile(
    r"OK STATUS MASK ([0-9]{1,2}) CAP ([1-6]) MOV (-1|[0-5]) ARM ([01]) SPEED ([1-5])"
    + "".join(" " + k + " " + SIX for k in ("POS", "GOAL", "LO", "HI", "REF"))
)


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"expected integer in [{low}, {high}]")
    return value


def pulse_window(axis, low, high, ref):
    bottom, top = HARD[integer(axis, 0, 5)]
    return (
        integer(low, bottom, top - 1),
        integer(high, low + 1, top),
        integer(ref, low, high),
    )


@dataclass(frozen=True)
class Status:
    mask: int
    cap: int
    moving: int
    armed: int
    speed: int
    sent_us: tuple
    goal_us: tuple
    low: tuple
    high: tuple
    ref: tuple
    measured_deg: None = None


def parse_status(line):
    match = STATUS.fullmatch(line)
    if not match:
        raise OSError("malformed STATUS")
    fields = match.groups()
    s = Status(*map(int, fields[:5]), *(tuple(map(int, v.split())) for v in fields[5:]))
    moving = []
    for i, (low, high) in enumerate(HARD):
        if (
            not low <= s.low[i] <= s.ref[i] <= s.high[i] <= high
            or s.low[i] == s.high[i]
        ):
            raise OSError("impossible calibration")
        if s.mask & (1 << i):
            if any(
                not s.low[i] <= v <= s.high[i] for v in (s.goal_us[i], s.sent_us[i])
            ):
                raise OSError("active axis outside window")
        elif s.goal_us[i] or s.sent_us[i]:
            raise OSError("released axis reports output")
        if s.goal_us[i] != s.sent_us[i]:
            moving.append(i)
    if (
        s.mask > 63
        or s.mask.bit_count() > s.cap
        or moving != ([] if s.moving < 0 else [s.moving])
        or (moving and s.armed)
    ):
        raise OSError("inconsistent V3 status")
    return s


class Controller:
    def __init__(self, transport: Transport | None = None, *, timeout=1.5, trace=None):
        self.timeout = deadline(timeout)
        self.transport = transport if transport is not None else Simulator()
        self.trace = trace
        self.lock = threading.RLock()
        self.closed = False
        self.pending = False
        self.motion_owner = None
        self._writer = None
        self.motion_fault = None
        self.stop_epoch = 0
        self.owns_outputs = False
        self.info()
        initial = self.status()
        if initial.mask or initial.armed:
            self.close()
            raise OSError("controller not idle on connection")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        with self.lock:
            if not self.closed:
                try:
                    if self.owns_outputs or self.pending:
                        self.stop()
                        state = self.status()
                        if state.mask or state.armed:
                            raise OSError("release not confirmed")
                finally:
                    self._discard()

    def _discard(self):
        if not self.closed:
            self.closed = True
            self.pending = False
            self.transport.close()

    def _request(self, command, expected=None):
        with self.lock:
            if self.closed:
                raise OSError("session closed; reconnect and verify released state")
            try:
                reply = self.transport.exchange(command, self.timeout)
                if self.trace:
                    self.trace(command, reply)
                if expected is None:
                    return parse_status(reply)
                if reply != expected:
                    raise OSError(f"{command.split()[0]}: {reply[:90]}")
            except Exception:
                self._discard()  # late ACK cannot be attributed to a later request
                raise

    def require_writer(self, owner=None):
        if self.motion_fault or self.closed:
            raise OSError(self.motion_fault or "session closed")
        if self.motion_owner is not owner:
            raise ValueError("motion owned by another operation")

    @contextmanager
    def write_as(self, owner):
        """Authorize only this lock-held transaction; a reservation may span threads."""
        with self.lock:
            self.require_writer(owner)
            previous, self._writer = self._writer, owner
            try:
                yield
            finally:
                self._writer = previous

    def stable_status(self):
        with self.lock:
            s = self.status()
            if s.moving != -1 or s.armed or self.pending or s.sent_us != s.goal_us:
                raise ValueError("firmware has an active ramp or ARM authorization")
            return s

    def claim_motion(self, owner):
        with self.lock:
            self.require_writer()
            status = self.stable_status()
            self.motion_owner = owner
            return status

    def release_motion(self, owner):
        with self.lock:
            if self.motion_owner is owner:
                self.motion_owner = None

    def _ack(self, command):
        with self.lock:
            self.require_writer(self._writer)
            self._request(command, "OK " + command.split()[0])

    def status(self):
        return self._request("STATUS")

    def info(self):
        self._request("INFO", "OK NANO_ARM_CONTROL V3")
        return "NANO_ARM_CONTROL V3"

    def ping(self):
        self._ack("PING")

    def halt(self):
        with self.lock:
            self.pending = False
            self.stop_epoch += 1
            self._request("HALT", "OK HALT")

    def stop(self):
        with self.lock:
            self.pending = False
            self.stop_epoch += 1
            self._request("STOP", "OK STOP")
            self.owns_outputs = False

    def capacity(self, count):
        self._ack(f"LIMIT {integer(count, 1, 6)}")

    def speed(self, step):
        self._ack(f"SPEED {integer(step, 1, 5)}")

    def calibrate(self, axis, low, high, ref):
        pulse_window(axis, low, high, ref)
        self._ack(f"RANGE {axis} {low} {high} {ref}")

    def widen(self, axis, side):
        self._ack(f"WIDEN {integer(axis, 0, 5)} {integer(side, 0, 1)}")

    def release(self, axis):
        self._ack(f"RELEASE {integer(axis, 0, 5)}")

    def authorize(self, axis, target, *, expected=None):
        integer(axis, 0, 5)
        with self.lock:
            s = self.status()
            if expected is not None and s != expected:
                raise OSError("firmware state changed before ARM")
            integer(target, s.low[axis], s.high[axis])
            if (
                s.armed
                or s.moving >= 0
                or (
                    not s.sent_us[axis]
                    and (target != s.ref[axis] or s.mask.bit_count() >= s.cap)
                )
            ):
                raise ValueError(
                    "busy, first pulse not reference, or hold cap exceeded"
                )
            self._ack(f"ARM {axis} {target}")
            self.pending = True

    def go(self):
        with self.lock:
            if not self.pending:
                raise ValueError("no authorization in this session")
            self.pending = False
            self._ack("GO")
            self.owns_outputs = True

    def move(self, axis, target, *, expected=None, before_go=None):
        with self.lock:
            self.authorize(axis, target, expected=expected)
            if before_go is not None:
                before_go()
            self.go()  # once only

    def advance(self, ms):
        if not isinstance(self.transport, Simulator):
            raise TypeError("virtual time requires a simulator")
        self._ack(f"SIM_TICK {integer(ms, 0, 10000)}")
