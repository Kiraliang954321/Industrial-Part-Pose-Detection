"""Post-step evidence of work on distinct parts, separate from dispatch decisions."""

import csv
from collections import Counter

import numpy as np


class Activity:
    period = .020

    def __init__(self, path, evaluation):
        self.evaluation = evaluation
        self.stream = (path / "activity.csv").open("x", newline="", encoding="utf-8")
        self.writer = csv.writer(self.stream, lineterminator="\n")
        self.writer.writerow(("sim_s", "arm", "job", "stage", "body", "loaded", "effective",
                              "joint_delta_rad", "tcp_delta_mm", "tcp_x", "tcp_y", "tcp_z",
                              "jaw_mm", *[f"q{i + 1}" for i in range(7)]))
        self.previous = {}
        self.last_sample = 0.
        self.counts = Counter()
        self.busy = Counter()
        self.active = Counter()
        self.wait = Counter()
        self.dual_grip = 0.
        self.triple_grip = 0.
        self.longest = 0.
        self.intervals = []
        self.open_interval = None
        self.working = set()

    def sample(self, flow, segments):
        now = flow.now
        if now - self.last_sample < self.period - 1e-8:
            return
        elapsed = now - self.last_sample
        self.last_sample = now
        work, loads = {}, set()
        self.working.clear()
        seen = set()
        for segment in segments:
            arm = segment.arm
            name = arm.name
            job = flow.current.get(name)
            if job is None:
                continue
            seen.add(name)
            self.busy[name] += elapsed
            joints, tcp = arm.joints, arm.tcp
            previous_q, previous_tcp = self.previous.get(name, (joints, tcp))
            self.previous[name] = (joints, tcp)
            dq = float(np.max(abs(joints - previous_q)))
            travel = float(1000 * np.linalg.norm(tcp - previous_tcp))
            body = None
            if segment.loaded and arm.gripping():
                body = self.evaluation.held_body(arm)
            loaded = body is not None and body == self.evaluation.selected.get(job.name)
            if loaded:
                loads.add(body)
            # Exclude waits, observation, approach with empty fingers, and
            # stationary servo noise even if the controller labels a phase active.
            moving = dq > .00015 or travel > .012
            effective = loaded and moving and not segment.name.endswith(("_observe", "_tare", "_stabilize"))
            if effective and body not in work and job.name not in work.values():
                work[body] = job.name
                self.working.add(name)
                self.active[name] += elapsed
            self.writer.writerow((round(now, 6), name, job.name, segment.name, body, int(loaded),
                                  int(effective), round(dq, 8), round(travel, 5), *np.round(tcp, 7),
                                  round(arm.aperture * 2000, 4), *np.round(joints, 7)))
        for name in flow.arms.keys() - seen:
            self.wait[name] += elapsed
            self.previous.pop(name, None)
        if len(loads) >= 2:
            self.dual_grip += elapsed
        if len(loads) == 3:
            self.triple_grip += elapsed
        self.counts[len(work)] += elapsed
        if len(work) == 3:
            jobs = sorted(work.values())
            if self.open_interval is None or self.open_interval["jobs"] != jobs:
                self.open_interval = {"start_s": now, "jobs": jobs}
                self.intervals.append(self.open_interval)
            self.open_interval.update(end_s=now, duration_s=now - self.open_interval["start_s"])
            self.longest = max(self.longest, self.open_interval["duration_s"])
        else:
            self.open_interval = None

    def summary(self, duration):
        total = max(duration, 1e-9)
        return {
            "sample_period_s": self.period, "busy_s": dict(self.busy), "waiting_s": dict(self.wait),
            "effective_s": dict(self.active), "dual_or_more_held_s": self.dual_grip,
            "triple_held_s": self.triple_grip, "longest_triple_s": self.longest,
            "two_effective_fraction": self.counts[2] / total,
            "three_effective_fraction": self.counts[3] / total,
            "triple_intervals": self.intervals,
        }

    def close(self):
        self.stream.close()
