"""One-owner serial coordination of three robots in the same physics loop."""

import time
from dataclasses import asdict

import numpy as np

from .config import LOAD_OFFSETS, OUTPUTS, STATIONS
from .evaluation import Evaluator
from .handling import SIDE, TRAVEL_Z, TURNED, insert, pick, place, turn_over
from .motion import DOWN, Motion, MotionFault
from .observation import Observation, Uncertain
from .ownership import Buffer, TransferFault
from .scheduling import LoadingApproach


class Coordinator:
    def __init__(self, cell, source, *, sink=None, tick=None, overlap=False):
        self.cell, self.source = cell, source
        self.evaluator = Evaluator(cell)
        self.sink = sink
        self.tick = tick
        self.motions = {name: Motion(arm, self._tick) for name, arm in cell.arms.items()}
        self.slots = {"I": Buffer("I", "R1", "R2"), "B": Buffer("B", "R2", "R3")}
        self.events = []
        self.frame = 0
        self.index = 0
        self.owner = "A"
        self.stage = None
        self.overlap = overlap
        self.preview = None
        self.next_wrench_sample = 0.
        self.started = time.perf_counter()

    @property
    def now(self):
        return float(self.cell.data.time)

    @property
    def job(self):
        return f"job-{self.index + 1:03d}"

    def _tick(self, arm, stage):
        key = (self.index, arm, stage)
        if key != self.stage:
            self.stage = key
            robot = self.cell.arms[arm]
            self.emit("stage", arm=arm, stage=stage, q_rad=robot.joints.tolist(),
                      tcp_m=robot.tcp.tolist(), grip_m=robot.aperture)
            if (self.overlap and arm == "R3" and stage == "D_tare"
                    and self.index + 1 < len(self.cell.parts)):
                try:
                    self.preview = LoadingApproach(self.motions["R1"], self.motions["R3"], self.now)
                    self.emit("lookahead_started", arm="R1", next_job=f"job-{self.index + 2:03d}")
                except MotionFault as exc:
                    self.emit("lookahead_skipped", arm="R1", reason=str(exc))
        if self.preview is not None:
            parallel, done = self.preview.advance(self.now)
            if parallel:
                self.emit("parallel_motion", arms=["R1", "R3"], next_job=f"job-{self.index + 2:03d}")
            if done:
                self.preview = None
                self.emit("lookahead_done", arm="R1")
        if arm == "R3" and stage in ("D_insert", "D_retreat_held") and self.now >= self.next_wrench_sample:
            robot = self.cell.arms[arm]
            self.emit("wrist_sample", arm=arm, stage=stage, wrench=robot.wrench.tolist(),
                      tcp_m=robot.tcp.tolist(), grip_m=robot.aperture)
            self.next_wrench_sample = self.now + .05
        if self.tick is not None:
            self.tick(self, arm, stage)

    def emit(self, event, **fields):
        record = {"event": event, "index": self.index, "job": self.job,
                  "part_token": f"p-{self.index + 1:03d}",
                  "sim_time_s": self.now, "wall_time_s": time.perf_counter() - self.started,
                  **fields}
        self.events.append(record)
        self.evaluator.observe(record)
        if self.sink is not None:
            self.sink(record)

    def _own(self, owner):
        self.owner = owner
        self.emit("ownership", owner=owner)

    def _inspect(self, zone, *, expected=None):
        try:
            return self._observe_round(zone, expected)
        except Uncertain:
            self.emit("reinspect", zone=zone)
            return self._observe_round(zone, expected)

    def _observe_round(self, zone, expected):
        poses = []
        frame_ids = []
        for _ in range(3):
            # Distinct render times while pose feedback and support have stabilized.
            self.motions["R1"].settle(.027, f"{zone}_observe")
            self.frame += 1
            try:
                poses.append(self.source.sample(self.index, zone, expected))
                frame_ids.append(self.frame)
            except Uncertain as exc:
                self.emit("observation_rejected", zone=zone, frame_id=self.frame, reason=str(exc))
                raise
            self.emit("frame", zone=zone, frame_id=self.frame, estimate=asdict(poses[-1]))
        first = poses[0]
        if any(p.face != first.face or np.linalg.norm(np.subtract(p.xyz, first.xyz)) > .0012
               for p in poses[1:]):
            raise Uncertain(f"{zone}: inconsistent frames")
        outcome = Observation(poses[-1], tuple(frame_ids), self.now)
        self.emit("observation", zone=zone, mode=self.source.mode, estimate=asdict(outcome.pose),
                  frame_ids=outcome.frames)
        return outcome

    def _ready(self, slot, lease):
        sender = self.cell.arms[slot.sender]
        slot.placed(lease, supported=self.cell.supported(slot.name),
                    clear=self.cell.clear_of(sender, slot.name), now=self.now)
        self._own(slot.name)

    def _claim(self, slot, lease, evidence):
        permit = slot.issue(lease, evidence.frames, observed_at=evidence.timestamp, now=self.now)
        self.emit("permit", zone=slot.name, epoch=lease.epoch, arm=slot.receiver,
                  frame_ids=permit.frame_ids, expires_at_s=permit.expires_at)
        slot.claim(permit, slot.receiver, now=self.now)
        self.emit("claimed", zone=slot.name, epoch=lease.epoch, arm=slot.receiver)

    def _picked(self, slot, lease):
        receiver = self.cell.arms[slot.receiver]
        slot.picked(lease, held=receiver.gripping(), clear=self.cell.clear_of(receiver, slot.name))
        self._own(slot.receiver)

    def _held_offset(self, zone, arm):
        observed = self._inspect(zone, expected=arm.tcp).pose
        if observed.face != "front" or not arm.gripping():
            raise Uncertain(f"{zone}: held orientation or grip unconfirmed")
        offset = arm.rotation.T @ (np.asarray(observed.xyz) - arm.tcp)
        if np.linalg.norm(offset) > .004:
            raise Uncertain(f"{zone}: in-hand displacement exceeds allowance")
        return offset

    def _one(self):
        r1, r2, r3 = self.motions.values()
        i, b = self.slots.values()
        self._own("A")
        expected = np.add(STATIONS["A"].xy, LOAD_OFFSETS[self.index])
        a = self._inspect("A", expected=expected)
        lease_i = i.reserve("R1", self.job)
        guard = pick(r1, a.pose.xyz, zone="A")
        self._own("R1")
        place(r1, STATIONS["I"], zone="I", guard=guard)
        self._ready(i, lease_i)

        detected = self._inspect("I")
        lease_b = b.reserve("R2", self.job)
        self._claim(i, lease_i, detected)
        flip = detected.pose.face == "back"
        guard = pick(r2, detected.pose.xyz, SIDE if flip else DOWN, zone="I")
        if not self.cell.clear_of(r2.arm, "I"):
            r2.move([*STATIONS["C"].xy, TRAVEL_Z], SIDE if flip else DOWN,
                    stage="I_separate", guard=guard)
        self._picked(i, lease_i)
        if flip:
            turn_over(r2, guard)
            self.emit("turnover", arm="R2")
        place(r2, STATIONS["B"], TURNED if flip else DOWN, zone="B", guard=guard)
        self._ready(b, lease_b)

        confirmed = self._inspect("B")
        if confirmed.pose.face != "front":
            raise Uncertain("B: final face is not acceptable")
        self._claim(b, lease_b, confirmed)
        guard = pick(r3, confirmed.pose.xyz, zone="B")
        offset = self._held_offset("R3_held", r3.arm)
        if not self.cell.clear_of(r3.arm, "B"):
            r3.move([*STATIONS["D"].xy, TRAVEL_Z], stage="B_separate", guard=guard)
        self._picked(b, lease_b)
        peak_force = insert(r3, offset, guard, lambda: self._held_offset("D_held", r3.arm))
        after = self._inspect("D")
        if (after.pose.face != "front" or not self.cell.supported("D")
                or np.linalg.norm(np.subtract(after.pose.xyz[:2], STATIONS["D"].xy)) > .0018):
            raise Uncertain("D: seated bearing could not be confirmed")
        self._own("D")
        self.emit("assembly", peak_wrist_delta_n=peak_force)

        # R3 clears the shaft with another real grasp so the next job can use it.
        guard = pick(r3, after.pose.xyz, zone="D_unload")
        self._own("R3")
        place(r3, OUTPUTS[self.index], zone="OUT", guard=guard)
        if self.cell.supported("D") or not self.cell.supported("A", xy=OUTPUTS[self.index].xy):
            raise MotionFault("D unloading did not clear the occupied fixture")
        self._own("OUT")
        self.emit("collected")

    def run(self):
        results = []
        stop = False
        for index in range(len(self.cell.parts)):
            self.index = index
            start = self.now
            wall_start = time.perf_counter()
            reason = None
            outcome = "SKIPPED_HOLD" if stop else "COMPLETE"
            if not stop:
                try:
                    self._one()
                except (MotionFault, TransferFault, Uncertain) as exc:
                    stop = True
                    reason = str(exc)
                    outcome = "HOLD"
                    for arm in self.cell.arms.values():
                        arm.hold()
                    self.emit("hold", zone=self.owner, reason=reason,
                              held_by=[arm.name for arm in self.cell.arms.values() if arm.gripping()],
                              slots={name: slot.state for name, slot in self.slots.items()},
                              details=getattr(exc, "__notes__", []))
            results.append({
                "job": self.job, "outcome": outcome, "reason": reason,
                "mode": self.source.mode, "assisted_grasp": False,
                "input_face": self.cell.faces[index],
                "sim_time_s": self.now - start, "wall_time_s": time.perf_counter() - wall_start,
            })
        # Attach independent measurements only after the controller has stopped.
        for result, facts in zip(results, self.evaluator.records):
            result["physical"] = facts
        return results
