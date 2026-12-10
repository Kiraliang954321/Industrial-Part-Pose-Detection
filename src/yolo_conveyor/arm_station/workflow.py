"""Bounded simulation business flow. Policy never sees fixture labels or fault flags."""

import time
from dataclasses import asdict, dataclass

from ..bearing_replay.contracts import MotionReceipt
from ..bearing_replay.station import BearingStation, receipt_problem


class Hold(Exception):
    pass


@dataclass(frozen=True)
class Request:
    job_id: str
    command_id: str
    observed: object
    timeout_s: float = 60.0


class SimArm:
    """Command accept, completed virtual V3 trajectory, and simulated scene outcome."""

    def __init__(self, motion, scene, *, cancel=lambda: False):
        self.motion, self.scene, self.cancel = motion, scene, cancel

    def execute(self, request, action, poses):
        with self.motion.sdk.lock:
            standalone = self.motion.kind is None
            if standalone:
                self.motion.reserve("automatic")
            elif self.motion.kind != "automatic":
                raise ValueError("sequence owns the arm")
        try:
            return self._execute(request, action, poses)
        except Hold:
            with self.motion.sdk.lock:
                if self.cancel() and self.motion.state == "RUNNING":
                    if self.motion.epoch == self.motion.sdk.stop_epoch:
                        self.motion.sdk.halt()
                    self.motion.sdk.stable_status()
                    self.motion.state = "ABORTED"
            raise
        finally:
            if standalone:
                self.motion.release()

    def _execute(self, request, action, poses):
        start = time.monotonic()
        elapsed = 0.0
        try:
            self.motion.start(poses, cancelled=self.cancel)
        except ValueError as exc:
            if self.motion.sdk.motion_fault is None:
                raise Hold(str(exc)) from exc
            raise
        while self.motion.state == "RUNNING":
            if (
                elapsed >= request.timeout_s
                or time.monotonic() - start > request.timeout_s
            ):
                self.motion.fault("simulation motion deadline")
                raise TimeoutError("simulation motion deadline")
            with self.motion.sdk.lock:
                if self.cancel():
                    raise Hold("operator_stopped")
                self.motion.tick(100)
            self.scene.now += 0.1
            elapsed += 0.1
        with self.motion.sdk.lock:
            if self.cancel():
                raise Hold("operator_stopped")
            if self.motion.state != "COMPLETED":
                raise OSError("missing simulation completion")
            self.motion.checkpoint()
            try:
                self.scene.completed(action)
            except ValueError as exc:
                raise Hold(str(exc)) from exc
        return MotionReceipt(
            request.job_id,
            request.command_id,
            "COMPLETED",
            True,
            self.scene.now,
            self.scene.stamp(),
            detail="simulated waypoint settled",
        )


class Workcell(BearingStation):
    def __init__(self, reader, journal, on_change=lambda r: None):
        super().__init__(reader, motion_timeout_s=60)
        self.journal, self.on_change = journal, on_change

    def run_cycle(
        self, job, recipe, source, adapter, model, *, clock, cancelled=lambda: False
    ):
        previous = self.journal.begin(job, recipe)
        if previous is not None:
            return previous
        r = self.journal.latest()
        after = None

        def publish(phase):
            r["phase"] = phase
            r["states"].append(phase)
            self.journal.save(r)
            self.on_change(r)

        def inspect(phase):
            nonlocal after
            if cancelled():
                raise Hold("operator_stopped")
            publish(phase)
            window = self._inspect(phase, source, after)
            if cancelled():
                raise Hold("operator_stopped")
            stamps = [p.stamp for p in window.packets]
            r["observations"].append(
                {
                    "phase": phase,
                    "face": window.face,
                    "reason": window.reason,
                    "readings": window.readings,
                    "stamps": [asdict(s) for s in stamps],
                }
            )
            if window.reason != "ok":
                raise Hold(window.reason)
            now = clock()
            if any(not 0 <= now - s.captured_at_s <= 1.0 for s in stamps):
                raise Hold("expired_acquisition")
            after = stamps[-1]
            return window.readings[-1]

        def run_action(action, poses):
            nonlocal after
            if cancelled():
                raise Hold("operator_stopped")
            publish(action.upper())
            req = Request(job, f"{job}-{action}", after)
            self.journal.action(job, action, "ACCEPTED")
            item = {
                "id": req.command_id,
                "phase": action,
                "status": "ACCEPTED",
                "targets_us": [list(p) for p in poses],
                "tcp_mm": [model.forward(p)["tcp_mm"] for p in poses],
            }
            r["actions"].append(item)
            try:
                receipt = adapter.execute(req, action, poses)
                problem = receipt_problem(receipt, req)
                if problem:
                    raise OSError(problem)
                after = receipt.retreat
            except Hold:
                item["status"] = "SIM_FAILED"
                self.journal.action(job, action, item["status"])
                raise
            except Exception as exc:
                item["status"] = "UNKNOWN"
                self.journal.action(job, action, item["status"])
                r["status"] = "UNKNOWN"
                adapter.motion.fault(exc)
                raise
            item["status"] = "SIM_COMPLETED"
            item["receipt"] = asdict(receipt)
            self.journal.action(job, action, item["status"])

        try:
            if cancelled():
                raise Hold("operator_stopped")
            if adapter.motion.kind is None:
                adapter.motion.reserve("automatic")
            reading = inspect("IDENTIFY")
            publish("PLAN")
            opened, closed = model.ref[5] + 35, model.ref[5] - 35
            pick = model.inverse(
                reading["candidate_mm"], roll_deg=-90, gripper_us=opened
            )
            x, y, z = reading["candidate_mm"]
            hover = model.inverse(
                [x, y, z + model.lift], roll_deg=-90, gripper_us=opened
            )
            fixed = model.inverse(model.inspection, roll_deg=-90, gripper_us=closed)
            grasp = model.pose([*pick[:5], closed])
            run_action("grasp", [hover, pick, grasp])
            run_action("inspect_pose", [[*hover[:5], closed], fixed])
            held = inspect("HELD_INSPECT")
            publish("DECIDE")
            roll = fixed[4]
            if held["observable"] == "back":
                corrected = model.inverse(
                    model.forward(fixed)["tcp_mm"], roll_deg=90, gripper_us=closed
                )
                run_action("correct", [corrected])
                roll = corrected[4]
            drop = model.pose([*pick[:4], roll, closed])
            raised = [*hover[:4], roll, closed]
            run_action(
                "place", [raised, drop, [*drop[:5], opened], [*raised[:5], opened]]
            )
            final = inspect("RECHECK")
            if final["observable"] != "front":
                raise Hold("wrong_face_after_place")
            with adapter.motion.sdk.lock:
                if cancelled():
                    raise Hold("operator_stopped")
                adapter.motion.checkpoint()
                r.update(status="PASS", reason="fresh_front_after_place")
                publish("COMPLETE")
        except Exception as exc:  # noqa: BLE001 - all adapter faults terminate and persist the job
            motion = adapter.motion
            with motion.sdk.lock:
                reason = str(exc) or type(exc).__name__
                if motion.sdk.motion_owner is motion and not (
                    motion.sdk.motion_fault or motion.sdk.closed
                ):
                    try:
                        if cancelled() and motion.epoch != motion.sdk.stop_epoch:
                            motion.sdk.stable_status()  # emergency stop superseded the trajectory
                        else:
                            motion.checkpoint()  # a visual rejection must not release a drifting axis
                    except (OSError, ValueError) as drift:
                        reason = str(drift)
                        if not motion.sdk.motion_fault and not motion.sdk.closed:
                            motion.fault(reason)
                if motion.sdk.motion_fault or motion.sdk.closed:
                    r["status"] = "UNKNOWN"
                elif r["status"] != "UNKNOWN":
                    r["status"] = "HOLD"
                r["reason"] = reason
                publish("HOLD")
        finally:
            adapter.motion.release()
        return r
