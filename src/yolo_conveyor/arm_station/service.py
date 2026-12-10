"""Single offline workstation owner, with durable commands and bounded UI history."""

import base64
import hashlib
import json
import logging
import os
import threading
import time
from collections import deque
from dataclasses import asdict
from logging.handlers import RotatingFileHandler
from pathlib import Path

import cv2

from ..bearing_replay.contracts import valid_id
from .bench import Bench
from .demo import simulate
from .journal import Journal
from .motion import Model, Motion, save_json
from .scene import CASES
from .sdk import Controller, integer, parse_status
from .transport import ROOT
from .vision import BearingVision, PartInspector, Plane, local_frames


class Service:
    def __init__(self, folder, default_model=None):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.owner = (self.folder / "console.lock").open("a+b")
        try:
            self.owner.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.owner.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.owner.close()
            raise RuntimeError("another console owns this offline station") from None
        self.journal = Journal(self.folder / "station.sqlite3")
        self.journal.recover_abandoned()
        with self.journal.db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, digest TEXT, outcome TEXT)"
            )
        self.lock = threading.RLock()
        self.stop_generation = 0
        self.log_lock = threading.Lock()
        self.events = deque(maxlen=160)
        self.logger = logging.getLogger(f"offline-station.{self.folder.resolve()}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.handler = RotatingFileHandler(
            self.folder / "station.log",
            maxBytes=2_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        self.logger.addHandler(self.handler)
        stored = self.load("profile.json", None)
        self.model = Model(stored)
        if stored is None and default_model:
            self.model.config["model"] = default_model
        self.plane = Plane(self.model.config["camera"])
        self.library = self.load(
            "library.json",
            {"poses": {"参考姿态": list(self.model.ref)}, "sequences": {}},
        )
        self.readers = {}
        self.vision_lock = threading.Lock()
        self.vision_status = "按需加载"
        self.worker = None
        self.cancel = threading.Event()
        self.shutdown = threading.Event()
        self.sdk = Controller(trace=self.trace)
        self.motion = Motion(self.sdk, self.model)
        self.bench = Bench(self.folder / "bench", self.log, self.journal)
        self.ticker = threading.Thread(target=self._ticker, daemon=True)
        self.ticker.start()
        self.log("system", "同源模拟器已连接，输出已释放")

    def load(self, name, default):
        path = self.folder / name
        return json.loads(path.read_text("utf-8")) if path.is_file() else default

    def log(self, kind, message):
        entry = {"time": time.strftime("%H:%M:%S"), "kind": kind, "message": message}
        with self.log_lock:
            self.events.append(entry)
            self.logger.info(json.dumps(entry, ensure_ascii=False))

    def trace(self, command, reply):
        if command == "STATUS":
            self.last = parse_status(reply)
        elif command not in ("PING",) and not command.startswith("SIM_TICK"):
            self.log("wire", f"{command} → {reply}")

    def _ticker(self):
        while not self.shutdown.wait(0.05):
            with self.lock:
                if (
                    self.busy
                    or self.sdk.closed
                    or self.sdk.motion_fault
                    or self.journal.locked()
                ):
                    continue
                try:
                    if self.motion.state == "RUNNING":
                        self.motion.tick(40)
                    elif self.motion.state == "PAUSED":
                        self.motion.checkpoint()  # owner holds the outputs; simulator time is frozen
                    elif self.sdk.motion_owner is None and (
                        self.last.mask or self.last.armed
                    ):
                        self.sdk.ping()
                        self.sdk.advance(40)
                        self.sdk.status()
                except (OSError, ValueError, RuntimeError) as exc:
                    self.log("error", str(exc))
                    if not self.sdk.motion_fault:
                        self.sdk.close()

    @property
    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def close(self):
        self.shutdown.set()
        self.bench.close()
        self.cancel.set()
        if self.worker:
            self.worker.join()
        self.ticker.join(timeout=3)
        try:
            self.sdk.close()
        finally:
            for reader in self.readers.values():
                if hasattr(reader, "close"):
                    reader.close()
            self.logger.removeHandler(self.handler)
            self.handler.close()
            self.owner.close()

    def bench_command(self, body, client):
        if body.get("op") not in ("connect", "leave"):
            return self.bench.command(body, client)
        with self.lock:
            if body.get("op") == "connect" and self.bench.mode is None:
                if self.busy or self.sdk.motion_owner or self.journal.locked():
                    raise ValueError("请先结束离线动作并处理未知任务")
                if not self.sdk.closed and self.sdk.stable_status().mask:
                    raise ValueError("切换设备前请 STOP 释放模拟输出")
            return self.bench.command(body, client)

    def state(self, client=None):
        bench = self.bench.snapshot(client)
        if bench["mode"]:
            with self.log_lock:
                logs = list(self.events)
            return {
                "mode": bench["mode"],
                "bench": bench,
                "logs": logs,
                "physical_gate": "CLOSED",
                "physical_connected": bench["mode"] == "HARDWARE"
                and bench["status_known"],
            }
        with self.lock, self.sdk.lock:
            if not self.sdk.closed:
                try:
                    self.sdk.status()  # query without advancing simulator time
                except (OSError, ValueError) as exc:
                    self.log("error", str(exc))
            s = self.last
            owner = self.sdk.motion_owner
            p = [v or r for v, r in zip(s.sent_us, self.model.ref)]
            try:
                preview = None if self.sdk.closed else self.model.forward(p)
            except ValueError:
                preview = (
                    None  # retain raw STATUS when the outputs leave the model's domain
                )
            with self.log_lock:
                events = list(self.events)
            return {
                "mode": "SIMULATOR",
                "bench": bench,
                "physical_gate": "CLOSED",
                "physical_connected": False,
                "simulator_connected": not self.sdk.closed,
                "status": asdict(s),
                "preview": preview,
                "profile": self.model.config,
                "library": self.library,
                "sequence": self.motion.state,
                "step": self.motion.index,
                "steps": len(self.motion.steps),
                "job": self.journal.latest(),
                "busy": self.busy,
                "motion_owner": owner.kind
                if owner
                else ("manual" if s.moving >= 0 or s.armed else "idle"),
                "motion_fault": self.sdk.motion_fault,
                "tcp_floor_mm": self.model.floor_mm,
                "locked": self.journal.locked(),
                "vision": self.vision_status,
                "logs": events,
                "cases": CASES,
            }

    def reader(self, profile):
        if profile == "station":
            profile = self.model.config["model"]
        if profile not in self.readers:
            if profile == "bearing_gallery_cpu":
                detector = BearingVision(self.plane)
            elif profile in ("bearing_gallery_onnx", "bearing_gallery_rknn"):
                from .portable import PortableGallery

                detector = BearingVision(
                    self.plane, PortableGallery(profile.rsplit("_", 1)[-1])
                )
            else:
                detector = PartInspector(
                    profile, ROOT / "runs/arm-station/models/a1.rknn"
                )
            self.readers[profile] = detector
        self.vision_status = profile
        return self.readers[profile]

    def inspect(self, path, profile, limit):
        integer(limit, 1, 120)
        if not self.vision_lock.acquire(blocking=False):
            raise ValueError("vision engine busy")
        try:
            packets = local_frames(path, limit=limit)
            rows = []
            reader = self.reader(profile)
            for packet in packets:
                reading = reader.observe([packet.bgr])[0]
                rows.append(
                    {
                        "index": packet.decoded_frame_index,
                        "time_s": packet.media_time_s,
                        "source_id": packet.stamp.source_id,
                        "reading": reading,
                    }
                )
                if len(rows) == 1:
                    image = packet.bgr.copy()
                    point = reading.get("center_px")
                    if point:
                        cv2.drawMarker(
                            image,
                            tuple(round(n) for n in point),
                            (45, 190, 246),
                            cv2.MARKER_CROSS,
                            18,
                            2,
                        )
                    ratio = min(1.0, 800 / max(image.shape[:2]))
                    if ratio < 1:
                        image = cv2.resize(image, None, fx=ratio, fy=ratio)
                    ok, encoded = cv2.imencode(".jpg", image)
                    if not ok:
                        raise OSError("preview encoding failed")
                    thumbnail = base64.b64encode(encoded).decode("ascii")
            self.log(
                "vision",
                f"{profile} · {len(rows)} 帧 · {rows[-1]['reading']['reason']}",
            )
            return {"frames": rows, "first_frame_jpeg": thumbnail}
        finally:
            self.vision_lock.release()

    def _run(self, job, case, motion):
        try:
            with self.vision_lock:
                reader = self.reader("station")
                result = simulate(
                    job,
                    case,
                    self.model,
                    self.sdk,
                    reader,
                    self.journal,
                    lambda r: self.log("job", f"{job} · {r['phase']}"),
                    self.cancel.is_set,
                    motion=motion,
                )
            self.log("job", f"{job} · {result['status']} · {result['reason']}")
        except Exception as exc:  # noqa: BLE001 - latch worker/model failures and expose the reason
            self.log("error", f"{job} · {exc}")
            # Loading the model can fail before the job reserves its ID.
            try:
                if self.journal.begin(job, case) is None:
                    r = self.journal.latest()
                    r.update(status="HOLD", phase="HOLD", reason=str(exc))
                    self.journal.save(r)
            except ValueError:
                pass
        finally:
            motion.release()

    def command(self, body):
        # Snapshot before waiting on the service lock. Only committed STOP/HALT changes this counter.
        generation = self.stop_generation
        if not isinstance(body, dict) or not valid_id(body.get("request_id")):
            raise ValueError("valid request_id required")
        identifier = body["request_id"]
        digest = hashlib.sha256(
            json.dumps(body, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        with self.lock, self.journal.db() as db:
            row = db.execute(
                "SELECT digest,outcome FROM requests WHERE id=?", (identifier,)
            ).fetchone()
            if row:
                if row[0] != digest:
                    raise ValueError("request ID conflict")
                if row[1] != "OK":
                    raise ValueError(row[1])
                return {"accepted": True, "duplicate": True}
            db.execute(
                "INSERT INTO requests VALUES (?,?,?)",
                (identifier, digest, "outcome unknown"),
            )
        try:
            with self.lock:
                op = body.get("op")
                if (
                    op in ("job", "play", "resume", "move", "enable", "jog")
                    and generation != self.stop_generation
                ):
                    raise ValueError("motion submission superseded by HALT/STOP")
                prepared = self._command(body)
                if op in ("halt", "stop"):
                    self.stop_generation += 1
            if prepared is not None:
                sequence, poses = prepared
                # Reservation already excludes all other writers. STOP can enter during IK/path checks.
                sequence.start(poses, reserved=True)
                self.log("command", "play")
            outcome = "OK"
        except Exception as exc:
            outcome = str(exc) or type(exc).__name__
            self.log("error", outcome)
            raise
        finally:
            with self.journal.db() as db:
                db.execute(
                    "UPDATE requests SET outcome=? WHERE id=?", (outcome, identifier)
                )
        return {"accepted": True, "duplicate": False}

    def _command(self, b):
        if self.bench.mode:
            raise ValueError("离线工位未选中")
        op = b["op"]
        if op in ("halt", "stop"):
            with self.sdk.lock:
                self.cancel.set()
                if op == "stop":
                    self.motion.abort()
                elif self.motion.state in ("RUNNING", "PAUSED"):
                    self.motion.pause()
                elif self.motion.kind == "sequence":
                    self.motion.abort(hold=True)
                else:
                    self.sdk.halt()
                self.sdk.status()
            return
        if op == "reset_sim" and not self.busy:
            if not self.sdk.closed and not self.sdk.motion_fault:
                self.sdk.require_writer()
                self.sdk.stable_status()
            self.sdk.close()
            self.sdk = Controller(trace=self.trace)
            self.motion = Motion(self.sdk, self.model)
            self.journal.retire_simulation()
            self.log("system", "已重新创建离线模拟器；历史动作 ID 保留")
            return
        if op == "job":
            job, case = b["job_id"], b["case"]
            if not valid_id(job) or len(job) > 80 or case not in CASES:
                raise ValueError("invalid task or scenario")
            with self.journal.db() as db:
                prior = db.execute(
                    "SELECT recipe FROM jobs WHERE id=?", (job,)
                ).fetchone()
            if prior is not None:
                if prior[0] != case:
                    raise ValueError("job ID payload conflict")
                return
        if (
            self.busy
            or self.journal.locked()
            or self.sdk.closed
            or self.sdk.motion_fault
        ):
            raise ValueError("station busy or locked")
        if op == "resume":
            self.motion.resume()
            return
        if self.motion.state in ("RESERVED", "PLANNING", "RUNNING", "PAUSED"):
            raise ValueError("sequence owns the arm")
        if op == "job":
            with self.sdk.lock:
                motion = Motion(self.sdk, self.model)
                motion.reserve("automatic")
                self.cancel.clear()
                try:
                    self.worker = threading.Thread(
                        target=self._run, args=(job, case, motion), daemon=True
                    )
                    self.worker.start()
                except Exception:
                    motion.release()
                    raise
        elif op in ("move", "enable", "jog"):
            with self.sdk.lock:
                self._manual_command(op, b)
        elif op in ("pose_save", "sequence_save", "play"):
            if op == "pose_save":
                value = list(self.model.pose(b["pose"]))
                category = "poses"
            else:
                if not isinstance(b["steps"], list) or not 1 <= len(b["steps"]) <= 64:
                    raise ValueError("provide 1..64 poses")
                value = [list(self.model.pose(p)) for p in b["steps"]]
                category = "sequences"
            if op == "play":
                sequence = Motion(self.sdk, self.model)
                sequence.reserve("sequence")
                self.motion = sequence
                return sequence, value
            else:
                name = b["name"]
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
                    raise ValueError("provide a 1..40 character name")
                updated = {
                    **self.library,
                    category: {**self.library[category], name: value},
                }
                save_json(self.folder / "library.json", updated)
                self.library = updated
        elif op == "profile":
            self.sdk.require_writer()
            if self.sdk.stable_status().mask or not self.vision_lock.acquire(
                blocking=False
            ):
                raise ValueError("release all outputs and finish vision before editing")
            try:
                self.set_profile(b["profile"])
            finally:
                self.vision_lock.release()
        else:
            raise ValueError("unsupported offline operation")
        self.log("command", op)

    def _manual_command(self, op, b):
        i = integer(b["axis"], 0, 5)
        self.sdk.require_writer()
        s = self.sdk.stable_status()
        self.sdk.ping()
        if op == "enable":
            if s.sent_us[i]:
                raise ValueError("axis already enabled")
            if not s.mask:
                self.sdk.capacity(6)
                self.sdk.speed(self.model.speed)
                for j in range(6):
                    self.sdk.calibrate(
                        j, self.model.low[j], self.model.high[j], self.model.ref[j]
                    )
            target = self.model.ref[i]
        else:
            if not s.sent_us[i]:
                raise ValueError("enable simulated axis first")
            if op == "jog":
                delta = integer(b["delta"], -10, 10)
                target = max(s.low[i], min(s.high[i], s.sent_us[i] + delta))
            else:
                target = integer(b["target"], s.low[i], s.high[i])
        self.sdk.move(i, target)
        self.sdk.status()

    def set_profile(self, config):
        model = Model(config)
        plane = Plane(model.config["camera"])
        if model.config["model"] not in (
            "bearing_gallery_cpu",
            "bearing_gallery_onnx",
            "bearing_gallery_rknn",
        ):
            raise ValueError("invalid station reader")
        for pose in self.library["poses"].values():
            model.pose(pose)
        for steps in self.library["sequences"].values():
            for pose in steps:
                model.pose(pose)
        if model.config["model"] != self.model.config["model"]:
            self.reader(
                model.config["model"]
            )  # require the local artifact and runtime before persisting
        save_json(self.folder / "profile.json", model.config)
        for reader in self.readers.values():
            if hasattr(reader, "close"):
                reader.close()
        self.model, self.plane = model, plane
        self.readers.clear()
        self.vision_status = "按需加载"
        self.motion = Motion(self.sdk, model)
