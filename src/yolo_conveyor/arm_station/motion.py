"""Five-axis provisional chain plus independent gripper. All units are explicit."""

import json
import math
import os
import tempfile
from dataclasses import replace
from pathlib import Path

from .sdk import HARD, Controller, integer
from .transport import ROOT, Simulator

DEFAULT = ROOT / "desktop_arm/offline/station.json"


def numbers(values, count):
    if (
        not isinstance(values, (list, tuple))
        or len(values) != count
        or not all(type(v) in (int, float) and math.isfinite(v) for v in values)
    ):
        raise ValueError(f"expected {count} finite numbers")
    return tuple(values)


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


class Model:
    def __init__(self, config=None):
        self.config = c = (
            json.loads(DEFAULT.read_text("utf-8")) if config is None else config
        )
        if c["schema"] != 1 or c["domain"] != "SIMULATION_ONLY":
            raise ValueError("provisional simulation profile required")
        self.low, self.high, self.ref = [
            numbers(c[k], 6) for k in ("low_us", "high_us", "ref_us")
        ]
        if (
            not isinstance(c["axis_names"], list)
            or len(c["axis_names"]) != 6
            or not all(isinstance(n, str) and 0 < len(n) < 40 for n in c["axis_names"])
        ):
            raise ValueError("six axis names required")
        for i, (lo, hi) in enumerate(HARD):
            integer(self.low[i], lo, hi - 1)
            integer(self.high[i], self.low[i] + 1, hi)
        self.pose(self.ref)
        self.offset = numbers(c["ref_deg"], 5)
        self.scale = numbers(c["deg_per_us"], 5)
        self.links = numbers(c["links_mm"], 3)
        (self.height,) = numbers([c["base_height_mm"]], 1)
        if any(not 0.001 <= abs(s) <= 2 for s in self.scale) or not all(
            0 < v <= 1000 for v in (*self.links, self.height)
        ):
            raise ValueError("invalid simulated dimensions or angle scale")
        self.speed = integer(c["speed_us_per_tick"], 1, 5)
        self.inspection = numbers(c["inspection_xyz_mm"], 3)
        (self.lift,) = numbers([c["lift_mm"]], 1)
        if (
            not 10 <= self.lift <= 100
            or self.inspection[2] < c["camera"]["plane_z_mm"] + self.lift
        ):
            raise ValueError(
                "fixed inspection pose needs clearance above the simulated pick plane"
            )
        for roll in (-90, 90):
            self.inverse(self.inspection, roll_deg=roll)

    def pose(self, targets):
        return tuple(
            integer(v, lo, hi)
            for v, lo, hi in zip(numbers(targets, 6), self.low, self.high)
        )

    def angles_for(self, p):
        return [
            base + (v - ref) * scale
            for v, ref, base, scale in zip(p[:5], self.ref, self.offset, self.scale)
        ]

    def pulses_for(self, angles):
        return [
            round(r + (v - o) / s)
            for r, v, o, s in zip(self.ref, angles, self.offset, self.scale)
        ]

    def forward(self, targets):
        p = self.pose(targets)
        angles = self.angles_for(p)
        yaw, shoulder, elbow, wrist, _ = map(math.radians, angles)
        points = [[0, 0, 0], [0, 0, self.height]]
        radius, z = 0, self.height
        for length, pitch in zip(
            self.links, (shoulder, shoulder + elbow, shoulder + elbow + wrist)
        ):
            radius += length * math.cos(pitch)
            z += length * math.sin(pitch)
            points.append([radius * math.cos(yaw), radius * math.sin(yaw), z])
        return {
            "points_mm": points,
            "tcp_mm": points[-1],
            "model_deg": angles,
            "pitch_deg": sum(angles[1:4]),
            "roll_deg": angles[4],
            "gripper_us": p[5],
            "measured_deg": None,
        }

    def inverse(self, xyz, *, pitch_deg=0.0, roll_deg=0.0, gripper_us=None):
        x, y, z = numbers(xyz, 3)
        pitch_deg, roll_deg = numbers([pitch_deg, roll_deg], 2)
        a, b, tool = self.links
        pitch = math.radians(pitch_deg)
        radial = math.hypot(x, y) - tool * math.cos(pitch)
        vertical = z - self.height - tool * math.sin(pitch)
        cos_elbow = (radial**2 + vertical**2 - a * a - b * b) / (2 * a * b)
        if abs(cos_elbow) > 1 + 1e-10:
            raise ValueError("unreachable XYZ")
        e = math.acos(min(1.0, max(-1.0, cos_elbow)))
        for elbow in (-e, e):
            shoulder = math.atan2(vertical, radial) - math.atan2(
                b * math.sin(elbow), a + b * math.cos(elbow)
            )
            angles = [
                math.degrees(math.atan2(y, x)),
                math.degrees(shoulder),
                math.degrees(elbow),
                math.degrees(pitch - shoulder - elbow),
                roll_deg,
            ]
            try:
                pulses = self.pulses_for(angles)
                target = self.pose(
                    [*pulses, self.ref[5] if gripper_us is None else gripper_us]
                )
            except ValueError:
                continue
            if self.matches_ik(target, xyz, pitch_deg, roll_deg):
                return target
        raise ValueError("no IK solution within joint windows and target tolerances")

    def matches_ik(self, target, xyz, pitch_deg, roll_deg):
        return math.dist(self.forward(target)["tcp_mm"], xyz) <= 2

    @property
    def floor_mm(self):
        return self.config["camera"]["plane_z_mm"] - 2  # inverse rounding budget, mm

    def above_plane_path(self, start, targets):
        """Order V3 single-axis ramps and check TCP height at each requested pulse."""
        floor = self.floor_mm
        pose = list(self.pose(start))
        path = []
        for target in targets:
            self.pose(target)
            while tuple(pose) != tuple(target):
                best = None
                for axis, (a, b) in enumerate(zip(pose, target)):
                    if a == b:
                        continue
                    candidate = pose.copy()
                    heights = []
                    step = 1 if b > a else -1
                    for v in range(a, b + step, step):
                        candidate[axis] = v
                        heights.append(self.forward(candidate)["tcp_mm"][2])
                    if min(heights) >= floor:
                        score = (min(heights), heights[-1])
                        if best is None or score > best[0]:
                            best = score, candidate
                if best is None:
                    raise ValueError("no single-axis TCP path above simulated plane")
                pose = best[1]
                path.append(tuple(pose))
        return path or [self.pose(start)]


class Motion:
    """One reservation spans planning, axis ramps, pause, and (for jobs) vision rechecks."""

    def __init__(self, sdk: Controller, model: Model):
        if not isinstance(sdk.transport, Simulator):
            raise TypeError("automatic motion is simulation-only")
        self.sdk, self.model = sdk, model
        self.state = "IDLE"
        self.kind = None
        self.expected = None
        self.steps = []
        self.index = 0

    def output_pose(self, state):
        # Released axes have no POS. In this simulator they start at the configured reference.
        return tuple(v or ref for v, ref in zip(state.sent_us, self.model.ref))

    def _check_height(self, state):
        z = self.model.forward(self.output_pose(state))["tcp_mm"][2]
        if z < self.model.floor_mm:
            raise ValueError(
                f"TCP below simulated floor: {z:.6f} < {self.model.floor_mm:.6f} mm"
            )

    def reserve(self, kind):
        with self.sdk.lock:
            self.sdk.require_writer()
            s = self.sdk.stable_status()
            self._check_height(s)
            if s.mask and (s.cap, s.speed, s.low, s.high, s.ref) != (
                6,
                self.model.speed,
                self.model.low,
                self.model.high,
                self.model.ref,
            ):
                raise ValueError("held outputs have incompatible V3 configuration")
            if self.sdk.claim_motion(self) != s:
                self.sdk.release_motion(self)
                raise ValueError("V3 changed while reserving motion")
            self.expected, self.epoch, self.kind = s, self.sdk.stop_epoch, kind
            self.state = "RESERVED"

    def release(self):
        with self.sdk.lock:
            if self.sdk.motion_owner is self:
                self.sdk.release_motion(self)
                self.kind = None

    def fault(self, reason):
        """HALT once on an intact channel. Keep ordinary writes locked until simulator reset."""
        with self.sdk.lock:
            if self.sdk.motion_fault is not None:
                return
            self.sdk.motion_fault = str(reason)
            self.state = "UNKNOWN"
            if not self.sdk.closed:
                self.sdk.halt()
                stopped = self.sdk.status()
                if stopped.moving != -1 or stopped.armed:
                    raise OSError("HALT not confirmed after motion fault")

    def _verify(self, observed, expected):
        self._check_height(observed)
        if (
            observed != expected
            or self.sdk.pending
            or self.epoch != self.sdk.stop_epoch
        ):
            raise ValueError(
                "V3 output or controller state differs from planned trajectory"
            )
        self.expected = observed

    def checkpoint(self):
        with self.sdk.lock:
            self.sdk.require_writer(self)
            try:
                self._verify(self.sdk.status(), self.expected)
            except (OSError, ValueError) as exc:
                self.fault(exc)
                raise

    def start(self, steps, *, cancelled=lambda: False, reserved=False):
        if not isinstance(steps, (tuple, list)) or not 1 <= len(steps) <= 64:
            raise ValueError("provide 1..64 poses")
        targets = [self.model.pose(p) for p in steps]
        with self.sdk.lock:
            if self.state in ("PLANNING", "RUNNING", "PAUSED"):
                raise ValueError("sequence already owns the arm")
            sequence = self.kind != "automatic"
            if reserved and self.state == "ABORTED":
                raise ValueError("operator_stopped")
            if sequence and not reserved:
                self.reserve("sequence")
            self.sdk.require_writer(self)
            initial = self.expected
            self.state = "PLANNING"
        try:
            with self.sdk.lock:
                if cancelled():
                    raise ValueError("operator_stopped")
                self.checkpoint()
            paths = []
            pose = self.output_pose(initial)
            for target in targets:
                paths.append(self.model.above_plane_path(pose, [target]))
                pose = target
            with self.sdk.write_as(self):
                if cancelled():
                    raise ValueError("operator_stopped")
                self.checkpoint()  # same mask, sent pulses, goals and config as the planning snapshot
                if initial.mask == 0:
                    self.sdk.ping()
                    self.sdk.capacity(6)
                    self.sdk.speed(self.model.speed)
                    for i in range(6):
                        self.sdk.calibrate(
                            i, self.model.low[i], self.model.high[i], self.model.ref[i]
                        )
                    configured = replace(
                        initial,
                        cap=6,
                        speed=self.model.speed,
                        low=self.model.low,
                        high=self.model.high,
                        ref=self.model.ref,
                    )
                    self.expected = configured
                    self.checkpoint()
                self.steps, self.paths = targets, paths
                self.index = self.segment = 0
                self.state = "RUNNING"
        except Exception as exc:
            with self.sdk.lock:
                if self.state == "PLANNING":
                    self.state = "IDLE"
                if sequence:
                    self.release()
                if self.state == "ABORTED":
                    raise ValueError("operator_stopped") from exc
                raise

    def _advance(self, ms):
        # Sample each 20 ms firmware ramp tick. On a final partial tick V3 may
        # either hold or take one step, depending on time already accumulated.
        while ms:
            s = self.expected
            dt = ms if s.moving < 0 else min(20, ms)
            self.sdk.advance(dt)
            observed = self.sdk.status()
            expected = s
            if s.moving >= 0:
                axis = s.moving
                old, goal = s.sent_us[axis], s.goal_us[axis]
                delta = min(abs(goal - old), s.speed) * (1 if goal > old else -1)
                pos = list(s.sent_us)
                pos[axis] += delta
                if dt == 20 or observed.sent_us != s.sent_us:
                    expected = replace(
                        s, sent_us=tuple(pos), moving=-1 if pos[axis] == goal else axis
                    )
            self._verify(observed, expected)
            ms -= dt

    def _send_axis(self, axis, target):
        s = self.expected
        pos, goals = list(s.sent_us), list(s.goal_us)
        value = target if pos[axis] else s.ref[axis]
        self.sdk.move(axis, value, expected=s)
        goals[axis] = value
        if not pos[axis]:
            pos[axis] = value
        expected = replace(
            s,
            mask=s.mask | (1 << axis),
            sent_us=tuple(pos),
            goal_us=tuple(goals),
            moving=axis if value != pos[axis] else -1,
        )
        self._verify(self.sdk.status(), expected)

    def tick(self, ms=20):
        integer(ms, 1, 500)
        with self.sdk.lock:
            if self.state != "RUNNING":
                return self.state
            with self.sdk.write_as(self):
                try:
                    self.checkpoint()  # reject drift before advancing even one virtual tick
                    self.sdk.ping()
                    self._advance(ms)
                    if self.expected.moving < 0:
                        path = self.paths[self.index]
                        for i, value in enumerate(path[self.segment]):
                            if self.expected.sent_us[i] != value:
                                self._send_axis(i, value)
                                break
                        else:
                            self.segment += 1
                            if self.segment == len(path):
                                self.index += 1
                                self.segment = 0
                            if self.index == len(self.steps):
                                self.state = "COMPLETED"
                                if self.kind == "sequence":
                                    self.release()
                except Exception as exc:
                    self.fault(exc)
                    raise
            return self.state

    def pause(self):
        with self.sdk.lock:
            if self.state not in ("RUNNING", "PAUSED"):
                raise ValueError("no running sequence")
            self.sdk.halt()
            self.epoch = self.sdk.stop_epoch
            expected = replace(
                self.expected, goal_us=self.expected.sent_us, moving=-1, armed=0
            )
            try:
                self._verify(self.sdk.status(), expected)
            except (ValueError, OSError) as exc:
                self.fault(exc)
                raise
            self.state = "PAUSED"

    def resume(self):
        with self.sdk.lock:
            if self.state != "PAUSED":
                raise ValueError("sequence not paused")
            self.checkpoint()
            self.state = "RUNNING"

    def abort(self, *, hold=False):
        with self.sdk.lock:
            if hold:
                self.sdk.halt()
            else:
                self.sdk.stop()
            self.state = "ABORTED"
            self.release()
