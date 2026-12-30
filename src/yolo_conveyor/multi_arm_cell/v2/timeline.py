"""Post-run charts from the timestamped, independent activity ledger."""

import csv
import json
import math
from collections import defaultdict

import cv2
import numpy as np

from .dashboard import BG, GOLD, GRAY, GREEN, LINE, PANEL, WHITE, label

LEFT, RIGHT = 157, 1720
COLORS = ((222, 179, 108), (161, 212, 77), (105, 172, 241), (206, 141, 210),
          (117, 199, 211), (211, 135, 104), (142, 141, 247), (218, 199, 137))


def intervals(path, period):
    """Break on missing samples, job changes, or an actual change of measured activity."""
    spans = defaultdict(list)
    with (path / "activity.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            now = float(row["sim_s"])
            level = 2 if int(row["effective"]) else int(row["loaded"])
            arm, job = row["arm"], row["job"]
            runs = spans[arm]
            if runs and now - runs[-1][1] <= 1.1 * period and runs[-1][2:] == [job, level]:
                runs[-1][1] = now
            else:
                runs.append([now - period, now, job, level])
    return spans


def _color(job):
    return COLORS[(int(job[1:]) - 1) % len(COLORS)]


def _axis(canvas, spans, y, begin, end, step, focus):
    def x(time):
        return LEFT + round((RIGHT - LEFT) * (time - begin) / (end - begin))

    if focus:
        lo, hi = x(focus["start_s"]), x(focus["end_s"])
        canvas[y:y + 207, lo:hi + 1] = (57, 77, 46)
    for t in np.arange(math.ceil(begin / step) * step, end + 1e-8, step):
        loc = x(t)
        cv2.line(canvas, (loc, y), (loc, y + 207), LINE)
        label(canvas, loc - 15, y + 234, f"{t:g}", GRAY, .46)
    for i, name in enumerate(("R1", "R2", "R3")):
        base = y + 35 + i * 68
        label(canvas, 48, base + 3, name, WHITE, .71, 2)
        cv2.line(canvas, (LEFT, base), (RIGHT, base), LINE)
        labels = {}
        for t0, t1, job, level in spans[name]:
            if t0 > end or t1 < begin:
                continue
            start, stop = x(max(t0, begin)), x(min(t1, end))
            if job not in labels:
                labels[job] = [start, stop]
            labels[job][1] = stop
            color = _color(job)
            if level == 0:
                color = tuple(round(v * .35) for v in color)
            height = (4, 9, 17)[level]
            cv2.rectangle(canvas, (start, base - height), (stop, base + height), color, -1)
        for job, (start, stop) in labels.items():
            if stop - start >= 37:
                label(canvas, (start + stop) // 2 - 14, base - 19, job, _color(job), .42)


def timeline(path):
    summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    a = summary["activity"]
    duration = max(.001, summary["sim_s"])
    spans = intervals(path, a["sample_period_s"])
    longest = max(a["triple_intervals"], key=lambda t: t["duration_s"], default=None)
    canvas = np.full((918, 1776, 3), BG, np.uint8)
    mode = "PARALLEL" if config["parallel"] else "SERIAL"
    label(canvas, 44, 55, config.get("version", "MAC-V2").replace("-", " / "), GREEN, .98, 2)
    label(canvas, 278, 55, f"{mode}     /     SEED {config['seed']}     /     {config['scenario'].upper()}",
          WHITE, .78, 2)
    label(canvas, 1190, 55, f"{summary['validated']} / {summary['planned']} VERIFIED"
          f"      {summary['validated_per_sim_min']:.2f} PER SIM MIN", WHITE, .68, 1, 530)
    label(canvas, 44, 101, f"Cycle window   /   {duration:.2f} simulation seconds", GRAY, .62)
    for i, (size, title) in enumerate(((4, "Scheduled"), (9, "Held"), (17, "Held + moving"))):
        x = 1040 + i * 225
        cv2.rectangle(canvas, (x, 94 - size), (x + 44, 94 + size), COLORS[0] if i else LINE, -1)
        label(canvas, x + 56, 100, title, GRAY, .51)
    step = next(t for t in (.1, .5, 1, 2, 5, 10, 20, 30, 50, 100, 200, 500, 1000) if t * 15 >= duration)
    _axis(canvas, spans, 137, 0., duration, step, longest)
    canvas[404:477] = PANEL
    values = [("2+ GRIPPERS LOADED", a["dual_or_more_held_s"]), ("3 LOADED", a["triple_held_s"]),
              ("3 MOVING / LONGEST", a["longest_triple_s"]), ("WALL TIME", summary["wall_s"])]
    for i, (title, value) in enumerate(values):
        x = 46 + 436 * i
        label(canvas, x, 450, title, GRAY, .5)
        label(canvas, x + 224, 451, f"{value:.2f} s", GREEN if i == 2 else WHITE, .75, 2)
    if longest:
        center = (longest["start_s"] + longest["end_s"]) / 2
        begin, stop = max(0., center - 6.), min(duration, center + 6.)
        focus = (f"Longest continuous three-job motion   /   {longest['start_s']:.2f} to "
                 f"{longest['end_s']:.2f} s    /    " + "   ".join(longest["jobs"]))
        label(canvas, 44, 527, focus, GREEN, .7, 1)
    else:
        begin, stop = 0., min(duration, 12.)
        label(canvas, 44, 527, "First pick    /    No three-job moving interval", GOLD, .7)
    _axis(canvas, spans, 564, begin, stop, 1., longest)
    label(canvas, 44, 854, "Each colour is one job.  Movement requires measured displacement and two-pad contact with the selected part.",
          WHITE, .57)
    label(canvas, 44, 890, "20 ms samples   /   Independent physical scoring   /   Times in simulation seconds   /   Simulation only", GRAY, .5)
    if not cv2.imwrite(str(path / "timeline.png"), canvas):
        raise OSError("cannot write the activity timeline")
