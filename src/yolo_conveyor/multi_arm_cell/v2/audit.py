"""Offline evidence checks. This module has no control, camera or model handles."""

import csv
import hashlib
import json
from collections import Counter
from itertools import groupby

import cv2

from yolo_conveyor.orientation.common import sha256


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit_resources(events, stopped):
    holders, slots, claims, frames = {}, {}, {}, {}
    counts = Counter()
    last_epoch = Counter()
    pending = set()
    previous = 0.
    for e in events:
        kind, now, zone, job = e["event"], e["sim_s"], e.get("zone"), e["job"]
        require(now >= previous, "simulation time went backwards")
        previous = now
        counts[kind] += 1
        if kind in ("acquired", "unlocked"):
            for key in e["keys"]:
                owner = (e["arm"], job)
                if kind == "acquired":
                    require(key not in holders, f"{key}: simultaneous claims")
                    holders[key] = owner
                else:
                    require(holders.pop(key, None) == owner, f"{key}: bad release")
        elif kind == "reserved":
            require(zone not in slots and e["epoch"] > last_epoch[zone], "slot overwritten")
            last_epoch[zone] = e["epoch"]
            slots[zone] = (job, e["epoch"], e["token"], e["revision"])
        elif kind == "frame":
            require(e["frame"] not in frames, "duplicate frame")
            frames[e["frame"]] = (zone, job, now)
        elif kind == "permit":
            ticket = e["ticket"]
            p = ticket["permit"]
            lease = p["lease"]
            bound = (job, lease["epoch"], ticket["token"], ticket["revision"])
            require(zone not in claims and slots.get(zone) == bound and e["token"] == ticket["token"]
                    and lease["slot"] == zone and lease["job"] == job, "cross-job permit")
            evidence = p["frame_ids"]
            require(len(evidence) >= 3 and sorted(set(evidence)) == evidence
                    and all(frames[i][:2] == (zone, job) for i in evidence)
                    and frames[evidence[-1]][2] == p["observed_at"] <= now < p["expires_at"],
                    "permit without fresh matching evidence")
            claims[zone] = p
            pending.add(zone)
        elif kind in ("claimed", "vacated"):
            require(zone in claims and slots[zone][:2] == (job, e["epoch"]), "wrong lease")
            if kind == "claimed":
                require(zone in pending and now < claims[zone]["expires_at"], "bad ticket consumption")
                pending.remove(zone)
            else:
                require(zone not in pending, "no pickup claim")
                del claims[zone], slots[zone]
    require(stopped or not (holders or slots or claims or pending), "dangling leases")
    require(counts["settled"] <= 1, "repeated initialization inside a batch")
    return dict(counts)


def audit_activity(path, activity):
    """Reconstruct distinct loaded, moving job overlap from actual samples."""
    longest, first, previous, jobs, example = 0., None, None, None, None
    period = activity["sample_period_s"]
    with path.open(encoding="utf-8", newline="") as stream:
        for stamp, rows in groupby(csv.DictReader(stream), key=lambda r: float(r["sim_s"])):
            group = [r for r in rows if r["effective"] == "1"]
            for r in group:
                require(r["body"] and r["loaded"] == "1" and
                        (float(r["joint_delta_rad"]) >= .00015 or float(r["tcp_delta_mm"]) >= .012),
                        "empty or stationary sample counted")
            require(all(len({r[k] for r in group}) == len(group) for k in ("arm", "body", "job")),
                    "duplicate job, arm or payload")
            if len(group) != 3:
                first = None
                continue
            current = {r["arm"]: r["job"] for r in group}
            if first is None or current != jobs or stamp - previous > period + 1e-6:
                first = stamp
            if stamp - first > longest:
                longest = stamp - first
                example = {"start_s": first, "end_s": stamp,
                           "arms": {r["arm"]: [r["job"], r["stage"], int(r["body"])] for r in group}}
            previous, jobs = stamp, current
    require(abs(activity["longest_triple_s"] - longest) < 1e-5, "overlap disagrees with activity log")
    return example


def inspect_movie(directory, duration):
    info = read(directory / "movie.json")
    video = directory / "workcell.mp4"
    stream = cv2.VideoCapture(str(video))
    decoded = 0
    try:
        require(stream.isOpened(), "cannot open recorded episode")
        require(abs(stream.get(cv2.CAP_PROP_FPS) - info["fps"]) < .001, "unexpected movie rate")
        while True:
            ok, frame = stream.read()
            if not ok:
                break
            require(list(frame.shape[1::-1]) == info["size"], "incorrect frame size")
            decoded += 1
    finally:
        stream.release()
    expected = int(duration * info["fps"] / info["speed"] + 1e-7) + 2
    require(decoded == info["frames"] == expected, "incomplete recording")
    return {**info, "decoded": decoded, "sha256": sha256(video),
            "playback_s": decoded / info["fps"]}


def audit_run(directory, plan, case):
    config = read(directory / "config.json")
    facts = read(directory / "evaluator.json")
    summary = read(directory / "summary.json")
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    require(config["source_sha256"] == {n: h for n, h in plan["source_sha256"].items()
                                         if config.get("version") == "MAC-V3" or not n.startswith("scripts/")},
            "different source revision")
    require(config["seed"] == case["seed"] and config["assets_sha256"] == plan["assets_sha256"],
            "wrong seed or robot model")
    require(len(facts["jobs"]) == summary["planned"] == config["count"]
            and [j["state"] for j in facts["jobs"]] == summary["outcomes"]
            and sum(j["physical_success"] for j in facts["jobs"]) == summary["validated"],
            "job accounting mismatch")
    require(not summary["hold"] or (directory / "hold_state.npy").exists(), "missing HOLD snapshot")
    counts = audit_resources(events, summary["hold"])
    example = audit_activity(directory / "activity.csv", summary["activity"])
    inventory = {f.name: sha256(f) for f in sorted(directory.iterdir()) if f.is_file()}
    files = sorted(file for e in events for file in e.get("images", []))
    require(len(set(files)) == len(files), "raw image was overwritten")
    inventory["rgb"] = {file: sha256(directory / file) for file in files}
    return config, facts, summary, events, counts, example, inventory
