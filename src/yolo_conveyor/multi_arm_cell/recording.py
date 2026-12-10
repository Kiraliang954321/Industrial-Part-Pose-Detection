"""Separate command, camera, and independent evaluation records."""

import json
import math
from collections import Counter, defaultdict

import cv2
import numpy as np


def write_json(path, payload):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def _label(image, message, position, scale=.53, color=(245, 245, 245)):
    cv2.putText(image, message, position, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def _annotation(image, record, name, *, draw_box=True):
    canvas = image.copy()
    estimate = record.get("estimate")
    if draw_box and estimate is not None and estimate["bbox"] is not None:
        x, y, w, h = estimate["bbox"]
        cv2.rectangle(canvas, (x, y), (x + w, y + h), (95, 232, 173), 2)
    cv2.rectangle(canvas, (0, 0), (canvas.shape[1], 49), (22, 31, 41), -1)
    _label(canvas, f'{name}  /  RGB frame {record["frame_id"]}', (10, 19))
    if estimate is not None:
        _label(canvas, f'{estimate["class_id"]}  |  {estimate["face"]}  |  {estimate["confidence"]:.2f}',
               (10, 40))
    else:
        _label(canvas, "UNCERTAIN", (10, 40), color=(86, 144, 253))
    return canvas


class Recorder:
    def __init__(self, directory, cell, source, *, video_speed=None):
        self.directory, self.cell, self.source = directory, cell, source
        self.events = None
        self.video = None
        self.video_speed = video_speed
        self.next_frame = 0.
        self.frames = 0
        self.image = None
        self.secondary = None
        self.stages = {arm: "park" for arm in cell.arms}
        self.collected = 0
        self.holds = 0

    def __enter__(self):
        self.directory.mkdir()
        if self.video_speed is not None:
            self.video = cv2.VideoWriter(str(self.directory / "workcell.mp4"),
                                        cv2.VideoWriter_fourcc(*"mp4v"), 12, (1120, 732))
            if not self.video.isOpened():
                self.video.release()
                raise RuntimeError("cannot open MP4 encoder")
        self.events = (self.directory / "events.jsonl").open("x", encoding="utf-8", newline="\n")
        return self

    def __exit__(self, *_):
        if self.events is not None:
            self.events.close()
        if self.video is not None:
            self.video.release()

    def event(self, record):
        self.events.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        self.events.flush()
        phase = record["event"]
        if phase == "stage":
            self.stages[record["arm"]] = record["stage"]
        elif phase == "lookahead_started":
            self.stages["R1"] = "next supply approach"
        elif phase == "lookahead_done":
            self.stages["R1"] = "awaiting next job"
        elif phase == "collected":
            self.collected += 1
        elif phase == "hold":
            self.holds += 1
        elif phase in ("frame", "observation_rejected") and self.source.mode == "vision":
            directory = self.directory / "rgb"
            directory.mkdir(exist_ok=True)
            for view, image in self.source.views.items():
                path = directory / f'{record["frame_id"]:05d}-{view}.png'
                if not cv2.imwrite(str(path), image):
                    raise OSError(f"could not write {path}")
            views = list(self.source.views.items())
            if views:
                name, first = views[0]
                self.image = _annotation(first, record, name)
                if len(views) > 1:
                    name, image = views[1]
                    self.secondary = _annotation(image, record, name, draw_box=False)
                else:
                    self.secondary = None

    def tick(self, flow, arm, stage):
        if self.video is None or flow.now < self.next_frame:
            return
        self.next_frame += self.video_speed / 12
        frame = np.full((732, 1120, 3), (20, 28, 37), np.uint8)
        overview = self.cell.capture("overview")
        frame[62:682, 16:704] = cv2.resize(overview[24:456], (688, 620), interpolation=cv2.INTER_LINEAR)
        for row, image in zip((62, 369), (self.image, self.secondary)):
            if image is not None:
                frame[row:row + 296, 757:1053] = cv2.resize(image, (296, 296), interpolation=cv2.INTER_AREA)
        _label(frame, "MAC-V1  |  Three-Panda workcell", (18, 30), .76)
        _label(frame, f'{self.source.mode.upper()}  |  {flow.job}  |  {arm}: {stage}  |  owner {flow.owner}',
               (18, 52), .53)
        _label(frame, f'Simulation {flow.now:06.2f} s  |  {self.video_speed:g}x playback  |  '
                      f'I {flow.slots["I"].state}  |  B {flow.slots["B"].state}', (18, 712), .57)
        self.video.write(frame)
        self.frames += 1


def _wilson(successes, total):
    if not total:
        return None
    z = 1.95996398454
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z / denominator * math.sqrt(p * (1 - p) / total + z * z / (4 * total ** 2))
    return [max(0., center - margin), min(1., center + margin)]


def _range(values):
    if not values:
        return None
    p50, p95 = np.percentile(values, [50, 95])
    return {"p50": float(p50), "p95": float(p95), "max": float(max(values))}


def finish_run(directory, mode, episodes):
    jobs = [job for episode in episodes for job in episode["jobs"]]

    def is_success(job):
        return (job["outcome"] == "COMPLETE" and job["physical"].get("assembled", False)
                and job["physical"].get("collected", False))

    successful = [job for job in jobs if is_success(job)]
    total_time = sum(e["sim_time_s"] for e in episodes)
    face_results = {}
    for face in sorted({job["input_face"] for job in jobs}):
        group = [job for job in jobs if job["input_face"] == face]
        count = sum(is_success(job) for job in group)
        face_results[face] = {"success": count, "scheduled": len(group), "wilson95": _wilson(count, len(group))}
    poses = [pose for job in jobs for pose in job["physical"].get("pose_errors", [])]
    decided = [pose for pose in poses if pose["face_correct"] is not None]
    zone_coverage = Counter(pose["zone"] for pose in poses)
    zone_attempts = Counter()
    stage_times = defaultdict(list)
    for e in episodes:
        zone_attempts.update(zone for _, zone in {
            (event["job"], event["zone"]) for event in e["events"]
            if event["event"] in ("frame", "observation_rejected")
        })
        changes = [event for event in e["events"] if event["event"] == "stage"]
        for i, event in enumerate(changes):
            end = changes[i + 1]["sim_time_s"] if i + 1 < len(changes) else e["sim_time_s"]
            stage_times[event["stage"]].append(max(0., end - event["sim_time_s"]))
    summary = {
        "mode": mode, "episodes": len(episodes), "scheduled_jobs": len(jobs),
        "physical_success": len(successful), "wilson95": _wilson(len(successful), len(jobs)),
        "unconfirmed_completions": sum(j["outcome"] == "COMPLETE" for j in jobs) - len(successful),
        "jobs_by_outcome": dict(Counter(j["outcome"] for j in jobs)),
        "failures": dict(Counter(j["reason"] for j in jobs if j.get("reason"))),
        "by_face": face_results, "coverage_by_zone": {
            zone: {"estimated": zone_coverage[zone], "attempted": attempted}
            for zone, attempted in sorted(zone_attempts.items())
        },
        "face_prediction_correct": sum(p["face_correct"] for p in decided),
        "face_prediction_count": len(decided),
        "conditional_center_error_mm": _range([p["center_error_mm"] for p in poses]),
        "conditional_axis_error_deg": _range([p["axis_error_deg"] for p in poses if p["axis_error_deg"] is not None]),
        "end_to_end_sim_s": _range([j["sim_time_s"] for j in jobs if j["outcome"] != "SKIPPED_HOLD"]),
        "end_to_end_wall_s": _range([j["wall_time_s"] for j in jobs if j.get("wall_time_s") is not None]),
        "stage_sim_s": {stage: _range(times) for stage, times in stage_times.items()},
        "validated_parts_per_sim_min": 60 * len(successful) / total_time if total_time else 0.,
        "sim_time_s": total_time,
        "real_device_gate": "CLOSED",
    }
    write_json(directory / "summary.json", summary)
    write_json(directory / "evaluator.json", {
        "mode": mode,
        "episodes": [{k: v for k, v in e.items() if k != "events"} for e in episodes],
    })
    return summary
