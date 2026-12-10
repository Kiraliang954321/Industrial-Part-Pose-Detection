"""Supervised V3 bench. The hardware and rehearsal paths use the same session controller."""

import hashlib
import hmac
import json
import secrets
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path

from ..bearing_replay.contracts import valid_id
from .bench_motion import (
    Operation,
    check_progress,
    issue,
    settle_after_halt,
    start_path,
    tick_operation,
)
from .bench_settings import Settings, debug_windows
from .calibration import (
    FACTORY,
    HARD,
    INITIAL,
    NAMES,
    PINS,
    CalibratedChain,
    new_calibration,
)
from .sdk import Controller, Status, integer
from .transport import SerialTransport, Simulator


def serial_ports():
    from serial.tools import list_ports

    return [
        {"port": p.device, "name": p.description} for p in sorted(list_ports.comports())
    ]


def confirmation(body, *names):
    if any(body.get(k) is not True for k in names):
        raise ValueError("缺少现场确认 · " + ", ".join(names))


class IntentExpired(ValueError):
    """A known, cancelled authorization. No GO was written."""


def idle_defaults():
    lo, hi, ref = zip(*INITIAL)
    return Status(0, 1, -1, 0, 2, (0,) * 6, (0,) * 6, lo, hi, ref)


def changed(values, index, value):
    return (*values[:index], value, *values[index + 1 :])


class Bench:
    def __init__(
        self, folder, log, journal, *, ports=serial_ports, transport=SerialTransport
    ):
        self.folder = Path(folder)
        self.log, self.journal = log, journal
        self.ports, self.transport = ports, transport
        self.lock = threading.RLock()
        self.mode = None
        self.owner = None
        self.sdk = None
        self.port = None
        self.last = None
        self.identity = None
        self.error = None
        self.phase = "DISCONNECTED"
        self.ready = False
        self.epoch = secrets.token_hex(12)
        self.barrier = 0
        self.order = 0
        self.last_presence_order = 0
        self.intent_secret = secrets.token_bytes(32)
        self.intent_lock = threading.Lock()
        self.pending_stops = {}
        self.request_until = None
        self.present_until = 0.0
        self.operation = None
        self.settings = None
        self.permits = set()
        self.progress = self.total = 0
        self.last_ping = self.ramp_deadline = 0.0
        self.result = "IDLE"
        self.pause = False
        self.closed = threading.Event()
        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

    def _trace(self, cmd, reply):
        if cmd not in ("PING", "STATUS") and not cmd.startswith("SIM_TICK"):
            self.log("wire", f"{self.mode} {self.port} · {cmd} → {reply}")
            if self.settings:
                self.settings.record(
                    {"time": time.time(), "command": cmd, "reply": reply}
                )

    def snapshot(self, client=None):
        with self.lock:
            s = self.last if self.phase == "CONNECTED" else None
            settings = self.settings
            reasons = settings.gates(s) if settings else ["请连接设备"]
            if not self.ready:
                reasons.append("待现场确认手动操作")
            if not s or s.cap != 6 or s.mask != 63:
                reasons.append("待确认六轴供电能力并分别启用六轴")
            angles, preview = settings.current(s) if settings else ([None] * 6, None)
            return {
                "mode": self.mode,
                "phase": self.phase,
                "session": self.epoch,
                "barrier": self.barrier,
                "ticket": self._ticket(int(time.monotonic()))
                if client and client == self.owner
                else None,
                "port": self.port,
                "identity": self.identity,
                "status": asdict(self.last) if self.last else None,
                "status_known": self.phase == "CONNECTED",
                "owned": bool(client and self.owner == client),
                "ready": self.ready,
                "error": self.error,
                "result": self.result,
                "physical_completed": False,
                "vision_gate": "CLOSED",
                "names": NAMES,
                "pins": PINS,
                "factory": FACTORY,
                "hard": HARD,
                "initial": INITIAL,
                "calibration": settings.cal if settings else None,
                "verified_windows": settings.verified if settings else {},
                "debug_ranges": settings.debug if settings else None,
                "library": settings.library
                if settings
                else {"poses": {}, "sequences": {}},
                "applied": sorted(settings.applied) if settings else [],
                "estimated": angles,
                "preview": preview,
                "requirements": reasons,
                "permits": sorted(self.permits),
                "step": self.progress,
                "total": self.total,
                "operation": self.operation.kind if self.operation else None,
            }

    def _open(self, b, client):
        if self.sdk or self.owner:
            raise ValueError("设备已有控制客户端，请先断开")
        mode = b.get("mode")
        if mode not in ("HARDWARE", "REHEARSAL"):
            raise ValueError("未知设备模式")
        confirmation(b, "supported", "unpowered", "supervised")
        self.mode = mode
        self.settings = None
        self.permits.clear()
        self.port = b.get("port") if mode == "HARDWARE" else "V3 C++"
        self.phase, self.last, self.identity = "CONNECTING", None, None
        try:
            if mode == "HARDWARE":
                if self.port not in {p["port"] for p in self.ports()}:
                    raise ValueError("所选端口不存在或设备已拔出")
                wire = self.transport(self.port, supported_and_unpowered=True)
            else:
                wire = Simulator()
            self.sdk = Controller(wire, trace=self._trace)
            self.identity = self.sdk.info()
            self.last = self.sdk.stable_status()
            if self.last != idle_defaults():
                raise OSError("连接时固件必须为已核验的 V3 默认空闲状态")
            label = b.get("device_label") or self.port
            if not isinstance(label, str) or len(label) > 64:
                raise ValueError("设备标识最多 64 个字符")
            self.settings = Settings(self.folder, mode, self.port + " / " + label)
        except Exception as exc:
            self._lost(exc)
            raise
        self.epoch = secrets.token_hex(12)
        self.order = 0
        self.last_presence_order = 0
        self.owner, self.phase, self.error = client, "CONNECTED", None
        self.present_until = time.monotonic() + 6
        self.ready = False
        self.progress = self.total = 0
        self.ramp_deadline = 0.0
        self.result = "IDLE"
        self.log("device", f"{mode} {self.port} · {self.identity} · MASK=0 CAP=1")

    def _lost(self, exc):
        self.phase, self.error, self.result = "UNKNOWN", str(exc), "UNKNOWN"
        if self.sdk:
            self.sdk._discard()
        self.sdk = self.owner = self.operation = None
        self.ready = False
        self.permits.clear()
        self.barrier += 1
        self.epoch = secrets.token_hex(12)
        self.log("error", f"{self.mode} {self.port} · {exc} · 状态未知，需重新连接")

    def _disconnect(self):
        if self.sdk:
            if self.last.mask or self.last.armed or self.ready:
                self._stop(True)
            self.sdk.close()
        self.sdk = self.owner = self.operation = None
        self.ready = False
        self.phase = "DISCONNECTED"
        self.epoch = secrets.token_hex(12)
        self.log("device", f"{self.port} 已断开")

    def _stop(self, release):
        self.barrier += 1
        if release:
            self.sdk.stop()
            s = self.sdk.stable_status()
        else:
            s = settle_after_halt(self.sdk, self.last)
        if release and s != idle_defaults():
            raise OSError("STOP 后未回到 V3 完整默认状态")
        self.last = s
        self._stopped(release)

    def _stopped(self, release):
        if release:
            self.ready = False
            self.permits.clear()
            if self.settings:
                self.settings.applied.clear()
        elif (
            self.operation
            and self.operation.kind != "jog"
            and self.operation.phase in ("RUNNING", "PAUSED")
        ):
            self.operation.phase = self.result = "PAUSED"
            return
        self._finish("STOPPED" if release else "HALTED")

    def _finish(self, result, reason=None):
        self.sdk.release_motion(self.operation)
        self.operation = None
        self.result = result
        if reason:
            self.error = reason
        self.log("motion", reason or result)

    def _fault(self, exc):
        if self.sdk and not self.sdk.closed:
            try:
                self.sdk.halt()
            except (OSError, ValueError) as stop_error:
                self.log("error", str(stop_error))
        self._lost(exc)

    def _ticket(self, second):
        return hmac.new(
            self.intent_secret,
            f"{self.epoch}/{self.barrier}/{second}".encode(),
            "sha256",
        ).hexdigest()

    def guard_motion(self):
        now = time.monotonic()
        with self.intent_lock:
            pending = bool(self.pending_stops.get(self.epoch))
        op = self.operation
        if (
            pending
            or not self.ready
            or not self.owner
            or now >= self.present_until
            or self.request_until is not None
            and now >= self.request_until
            or op
            and op.kind == "jog"
            and now >= op.expires
        ):
            self._stop(False)
            raise IntentExpired("运动许可在发送 GO 前已取消或过期")

    def _intent(self, body, previous):
        order = integer(body.get("order"), 1, 2**53 - 1)
        now = int(time.monotonic())
        ticket = body.get("ticket")
        if isinstance(ticket, str) and order > previous:
            for n in (now, now - 1):
                if secrets.compare_digest(ticket, self._ticket(n)):
                    return order, n + 2
        raise ValueError("请求乱序或操作意图过期")

    def command(self, b, client):
        session = b.get("session") if isinstance(b, dict) else None
        preempt = bool(
            session == self.epoch
            and client
            and client == self.owner
            and b.get("op") in ("halt", "stop", "disconnect", "leave")
        )
        if preempt:
            with self.intent_lock:
                self.pending_stops[session] = 1 + self.pending_stops.get(session, 0)
        try:
            return self._command(b, client)
        finally:
            if preempt:
                with self.intent_lock:
                    self.pending_stops[session] -= 1
                    if not self.pending_stops[session]:
                        del self.pending_stops[session]

    def _command(self, b, client):
        if (
            not isinstance(b, dict)
            or not isinstance(client, str)
            or not 32 <= len(client) <= 128
        ):
            raise ValueError("需要当前页面的控制标识")
        op = b.get("op")
        with self.lock:
            if b.get("session") != self.epoch:
                raise ValueError("连接会话已变更，请刷新设备状态")
            if self.owner and not secrets.compare_digest(self.owner, client):
                raise ValueError("当前页面只读，控制权属于另一客户端")
            if op == "presence":
                if not self.owner or time.monotonic() >= self.present_until:
                    raise ValueError("控制租约已失效")
                self.last_presence_order, _ = self._intent(b, self.last_presence_order)
                self.present_until = time.monotonic() + 6
                self._renew_jog(b)
                return {"accepted": True}
            if not valid_id(b.get("request_id")):
                raise ValueError("需要唯一请求 ID")
            key = "bench-" + b["request_id"]
            digest = hashlib.sha256(
                json.dumps(b, sort_keys=True, allow_nan=False).encode()
            ).hexdigest()
            with self.journal.db() as db:
                row = db.execute(
                    "SELECT digest,outcome FROM requests WHERE id=?", (key,)
                ).fetchone()
                if row:
                    if row != (digest, "OK"):
                        raise ValueError("请求已消费或结果未知，禁止重发")
                    return {"accepted": True, "duplicate": True}
                db.execute(
                    "INSERT INTO requests VALUES (?,?,?)", (key, digest, "UNKNOWN")
                )
            try:
                payload = None
                if op == "connect":
                    self._open(b, client)
                elif op == "leave" and not self.sdk:
                    self.mode = None
                    self.epoch = secrets.token_hex(12)
                elif not self.sdk or not self.owner:
                    raise ValueError("请先连接设备")
                elif op in ("disconnect", "leave"):
                    self._disconnect()
                    if op == "leave":
                        self.mode = None
                elif op in ("halt", "stop"):
                    self._stop(op == "stop")
                elif (
                    time.monotonic() >= self.present_until
                    or b.get("barrier") != self.barrier
                ):
                    raise ValueError("控制租约或停止代次已改变")
                elif op == "inspect":
                    self.identity = self.sdk.info()
                    self._sync()
                else:
                    self.order, self.request_until = self._intent(b, self.order)
                    payload = self._control(op, b)
                result = "OK"
            except Exception as exc:
                result = str(exc)
                if self.sdk and (self.sdk.closed or isinstance(exc, OSError)):
                    self._fault(exc)
                raise
            finally:
                self.request_until = None
                with self.journal.db() as db:
                    db.execute(
                        "UPDATE requests SET outcome=? WHERE id=?", (result, key)
                    )
            return {"accepted": True, "data": payload}

    def _renew_jog(self, b):
        op = self.operation
        if (
            op
            and op.kind == "jog"
            and time.monotonic() < op.expires
            and b.get("jog_id") == op.jog_id
        ):
            op.expires = time.monotonic() + 0.65

    def _sync(self):
        s = self.sdk.status()
        check_progress(self.last, s)
        self.last = s
        if s.moving >= 0 and time.monotonic() > self.ramp_deadline:
            raise OSError("固件斜坡完成超时，动作结果未知")

    def _expect(self, expected):
        actual = self.sdk.status()
        if actual != expected:
            raise OSError("固件回读状态与命令预期不一致")
        self.last = actual

    def chain(self):
        return CalibratedChain(self.settings.cal)

    def _preflight(self, kind):
        issues = self.settings.gates(self.last)
        if self.last.cap != 6 or self.last.mask != 63:
            issues.append("需要容量 6 且六轴已独立启用")
        if kind not in self.permits:
            issues.append("缺少本次会话的 " + kind + " 现场许可")
        if issues:
            raise ValueError("；".join(issues))

    def _control(self, op, b):
        self._sync()
        s = self.last
        if op == "export":
            if s.mask:
                raise ValueError("导出前请全部卸力")
            return self.settings.export(b.get("include_records", True) is True)
        if op == "resume":
            if not self.operation or self.operation.phase != "PAUSED":
                raise ValueError("没有暂停中的动作")
            confirmation(b, "supervised")
            self._preflight(self.operation.kind)
            self.sdk.stable_status()
            self.operation.phase = self.result = "RUNNING"
            return
        self.sdk.require_writer()
        if op == "save_debug":
            self.settings.save_debug(debug_windows(b.get("ranges")))
        elif op in ("measure", "zero_here"):
            i = integer(b.get("axis"), 0, 5)
            if s.moving >= 0 or s.armed or not s.sent_us[i]:
                raise ValueError("需要该轴已启用且输出稳定")
            confirmation(b, "observed")
            p = s.sent_us[i]
            row = dict(self.settings.cal["axes"][i])
            if op == "measure":
                row["points"] = [pair for pair in row["points"] if pair[0] != p] + [
                    [p, b.get("value")]
                ]
            else:
                if i == 5:
                    raise ValueError("夹爪使用实测开度")
                row.update(zero_us=p, zero_deg=b.get("value", 0))
            self.settings.edit({"axis": i, "row": row})
            self.permits.clear()
        elif op in ("save_pose", "capture_pose", "save_sequence"):
            if op == "capture_pose" and (s.mask != 63 or s.moving >= 0 or s.armed):
                raise ValueError("记录当前姿态需要六轴均启用且稳定")
            poses = (
                b.get("steps")
                if op == "save_sequence"
                else [list(s.sent_us) if op == "capture_pose" else b.get("pose")]
            )
            self.settings.store_pose_or_sequence(
                b.get("name"), poses, op == "save_sequence"
            )
        elif op in ("draft", "geometry", "import", "defaults"):
            if s.mask or s.armed:
                raise ValueError("编辑标定前请全部卸力")
            if op == "draft":
                self.settings.edit(b)
            if op == "geometry":
                self.settings.set_geometry(b.get("geometry"))
            if op == "import":
                self.settings.import_file(b["data"])
            if op == "defaults":
                confirmation(b, "confirmed")
                self._stop(True)
                self.settings.import_file(
                    new_calibration(self.mode, self.settings.device)
                )
                self.settings.remember_window()
            self.permits.clear()
        elif op == "ready":
            confirmation(b, "supported", "supervised", "power_checked")
            if s.mask:
                raise ValueError("准备确认前需全部释放")
            self.sdk.ping()
            self.last_ping = time.monotonic()
            self.ready = True
        elif not self.ready:
            raise ValueError("需另行确认现场供电、机械支撑和有人操作")
        else:
            self._actuate(op, b)
        self.settings.record(
            {
                "time": time.time(),
                "op": op,
                "axis": b.get("axis"),
                "note": str(b.get("note", ""))[:500],
                "sent_us": self.last.sent_us,
                "goal_us": self.last.goal_us,
            }
        )

    def _actuate(self, op, b):
        s = self.sdk.stable_status()
        check_progress(self.last, s)
        self.last = s
        self.sdk.ping()
        if op in ("apply_debug", "restore_debug"):
            confirmation(b, "mechanical_checked", "released_checked", "supervised")
            if s.mask:
                raise ValueError("应用六轴调试行程前请全部释放输出")
            restore = op == "restore_debug"
            rows = self.settings.debug["confirmed"] if restore else b.get("ranges")
            if restore and rows is None:
                raise ValueError("本设备还没有已确认的调试行程")
            self._apply_debug(debug_windows(rows), restore)
        elif op == "capacity":
            count = integer(b.get("count"), 1, 6)
            if s.mask:
                raise ValueError("调整容量前请全部卸力")
            if count > 1:
                confirmation(b, "load_checked")
            self.sdk.capacity(count)
            self._expect(replace(s, cap=count))
        elif op == "speed":
            value = integer(b.get("speed"), 1, 5)
            self.sdk.speed(value)
            self._expect(replace(s, speed=value))
        elif op == "permit":
            kind = b.get("kind")
            if kind not in ("pose", "sequence", "cartesian"):
                raise ValueError("未知许可")
            confirmation(b, "supervised", "path_checked")
            issues = self.settings.gates(s)
            if issues or s.mask != 63 or s.cap != 6:
                raise ValueError("请先完成标定、供电及六轴启用")
            self.permits.add(kind)
        elif op in ("pose", "sequence", "cartesian"):
            self._preflight(op)
            confirmation(b, "supervised")
            chain = self.chain()
            if op == "cartesian":
                poses = [
                    chain.inverse(
                        b.get("xyz"),
                        pitch_deg=b.get("pitch"),
                        roll_deg=b.get("roll"),
                        gripper_us=s.sent_us[5],
                    )
                ]
            elif op == "pose":
                poses = [chain.pose(b.get("pose"))]
            else:
                steps = b.get("steps")
                if not isinstance(steps, list) or not 1 <= len(steps) <= 64:
                    raise ValueError("需要 1–64 个姿态")
                poses = [chain.pose(p) for p in steps]
            self.progress, self.total = 0, len(poses)
            start_path(self, op, poses)
        else:
            self._axis(op, b, s)

    def _write_window(self, axis, window):
        s = self.last
        self.sdk.calibrate(axis, *window)
        self._expect(
            replace(
                s,
                low=changed(s.low, axis, window[0]),
                high=changed(s.high, axis, window[1]),
                ref=changed(s.ref, axis, window[2]),
            )
        )

    def _apply_debug(self, windows, restore):
        # RANGE is per-axis. Publish a confirmed profile only after all six readbacks.
        self.settings.applied.clear()
        self.permits.clear()
        for i, window in enumerate(windows):
            with self.intent_lock:
                stopping = bool(self.pending_stops.get(self.epoch))
            now = time.monotonic()
            if stopping or now >= min(self.present_until, self.request_until):
                self._stop(True)
                raise IntentExpired("批量应用已中断，固件已恢复默认窗口")
            self._write_window(i, window)
        self.barrier += 1  # Pending enables must not use a superseded reference pulse.
        if not restore:
            self.settings.save_debug(windows, confirmed=True)

    def _axis(self, op, b, s):
        i = integer(b.get("axis"), 0, 5)
        row = self.settings.cal["axes"][i]
        if op == "apply":
            confirmation(b, "observed")
            if s.mask:
                raise ValueError("应用标定需要全部释放")
            window = (row["lo_us"], row["hi_us"], row["ref_us"])
            self._write_window(i, window)
            self.settings.applied.add(i)
            self.settings.remember_window(i)
            self.permits.clear()
        elif op == "widen":
            side = integer(b.get("side"), 0, 1)
            confirmation(b, "observed")
            edge = (s.low[i], s.high[i])[side]
            if s.sent_us[i] != edge or edge == HARD[i][side]:
                raise ValueError("需先到达可扩展的窗口端点")
            self.sdk.widen(i, side)
            expected = (
                min(edge + 25, HARD[i][1]) if side else max(edge - 25, HARD[i][0])
            )
            self._expect(
                replace(s, high=changed(s.high, i, expected))
                if side
                else replace(s, low=changed(s.low, i, expected))
            )
            self.settings.applied.discard(i)
            self.permits.clear()
        elif op == "enable":
            if s.mask & (1 << i) or s.mask.bit_count() >= s.cap:
                raise ValueError("该轴已启用或已达到保持容量")
            issue(self, i, s.ref[i])
        elif op == "release":
            if not s.mask & (1 << i):
                raise ValueError("该轴已释放")
            self.sdk.release(i)
            self._expect(
                replace(
                    s,
                    mask=s.mask & ~(1 << i),
                    sent_us=changed(s.sent_us, i, 0),
                    goal_us=changed(s.goal_us, i, 0),
                )
            )
            self.permits.clear()
        elif op in ("move", "jog"):
            if not s.sent_us[i]:
                raise ValueError("需先显式启用该轴")
            if op == "move":
                issue(self, i, integer(b.get("target"), s.low[i], s.high[i]))
            else:
                step = integer(b.get("step"), 1, 25)
                direction = b.get("direction")
                if (
                    type(direction) is not int
                    or direction not in (-1, 1)
                    or not valid_id(b.get("jog_id"))
                ):
                    raise ValueError("点动方向或标识无效")
                op = Operation(
                    "jog",
                    phase="RUNNING",
                    axis=i,
                    delta=step * direction * (-1 if row["reverse_jog"] else 1),
                    expires=time.monotonic() + 0.65,
                    jog_id=b["jog_id"],
                )
                self.sdk.claim_motion(op)
                self.operation = op
                self.result = "JOG"
        else:
            raise ValueError("不支持该台架操作")

    def _tick(self):
        if not self.sdk:
            return
        if time.monotonic() >= self.present_until:
            self._disconnect()
            self.error = "控制页租约到期；会话已断开"
            return
        with self.sdk.write_as(self.sdk.motion_owner):
            if self.mode == "REHEARSAL":
                self.sdk.advance(50)
            self._sync()
            now = time.monotonic()
            if self.ready and now - self.last_ping >= 0.45:
                self.sdk.ping()
                self.last_ping = now
            tick_operation(self, now)

    def _loop(self):
        while not self.closed.wait(0.05):
            with self.lock:
                try:
                    self._tick()
                except IntentExpired:
                    continue
                except Exception as exc:  # noqa: BLE001 - fail closed on any heartbeat/execution worker error
                    self._fault(exc)

    def close(self):
        self.closed.set()
        self.worker.join(timeout=4)
        with self.lock:
            try:
                self._disconnect()
            except OSError as exc:
                self._lost(exc)
