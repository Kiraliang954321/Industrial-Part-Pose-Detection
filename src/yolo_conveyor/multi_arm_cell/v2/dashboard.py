"""A read-only workcell view: live tool cameras plus the actual RGB evidence."""

import math
from collections import Counter

import cv2
import numpy as np

from .native import camera
from .recipes import STATIONS

WIDTH, HEIGHT = 1600, 960
BG = (25, 19, 14)
PANEL = (43, 33, 24)
LINE = (69, 55, 42)
WHITE = (244, 241, 232)
GRAY = (183, 165, 148)
GREEN = (171, 231, 96)
GOLD = (85, 192, 255)
RED = (103, 126, 255)
BLUE = (255, 191, 108)
ARMS = {"R3": (GOLD, "ASSEMBLY", "D2"), "R2": (GREEN, "ORIENTATION", "C"), "R1": (BLUE, "FEED", "A")}
PARTS = {"bearing": "BRG", "gear": "G18", "gear_l": "G22", "unknown": "?"}


def label(canvas, x, y, value, color=WHITE, size=.5, bold=1, max_width=None):
    value = str(value)
    if max_width:
        width = cv2.getTextSize(value, cv2.FONT_HERSHEY_SIMPLEX, size, bold)[0][0]
        size *= min(1., max_width / max(width, 1))
    cv2.putText(canvas, value, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, color, bold, cv2.LINE_AA)


def annotate(image, detections, size, selected=None):
    """Draw only projections derived from the archived frame's own detections."""
    frame = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA)
    scale = size / image.shape[0]
    for p in detections:
        track = p["track"]
        chosen = track is not None and track == selected
        color = GOLD if p["reason"] else GREEN if chosen else WHITE
        x, y, w, h = [round(v * scale) for v in p["bbox"]]
        cv2.rectangle(frame, (x, y), (x + w, y + h), color, 3 if chosen else 1, cv2.LINE_AA)
        face = {"front": "F", "back": "B", "side": "S"}.get(p["face"], "?")
        tag = f"{PARTS[p['recipe']]} {face}"
        if p["reason"]:
            tag = "DEFER" if p["recipe"] != "unknown" else "UNKNOWN"
            if p["reason"] == "view changed":
                tag = "CHECK"
        x = min(x, size - 67)
        y = y - 4 if y > 19 else min(size - 3, y + h + 15)
        length = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, .4, 1)[0][0]
        cv2.rectangle(frame, (x, y - 13), (x + length + 6, y + 2), BG, -1)
        label(frame, x + 3, y - 2, tag, color, .4)
    return frame


class Dashboard:
    title = "MAC-V2"

    def __init__(self, native, args):
        self.native = native
        self.args = args
        self.supply = self.station = None
        self.selected = None
        self.message = "Settling on the feed tray"
        self.wrist = None

    def notice(self, row, images):
        kind, zone = row["event"], row.get("zone")
        if kind in ("frame", "uncertain") and images:
            image = next(iter(images.values()))
            if zone in ("A", "A_after"):
                self.supply = row, image
                self.selected = None
            else:
                self.station = row, image
            if kind == "uncertain":
                self.message = row["reason"]
        if kind == "selected":
            self.selected = row["estimate"]["track"]
            p = row["estimate"]
            self.message = (f"{row['job']}   Track {p['track']:02d}   /   {p['recipe']}  {p['face']}"
                            f"   /   fit {p['quality']:.2f}")
        if kind in ("reinspect", "quarantined", "defer", "deferred", "hold"):
            self.message = row["reason"]
        if kind == "rescanned":
            self.message = f"{row['job']}   Removed track {row['track']:02d}   /   {len(row['remaining'])} left"
        if kind == "wrist":
            self.wrist = row

    def _header(self, canvas, flow, activity, status, speed):
        states = Counter(job.state for job in flow.jobs)
        complete, rejected = states["COMPLETE"], states["REJECTED"]
        rate = 60 * complete / max(flow.now, .001)
        label(canvas, 24, 40, self.title.replace("-", " / "), GREEN, .86, 2)
        label(canvas, 24, 63, "PANDA   /   MUJOCO", GRAY, .42)
        active = len(activity.working)
        fields = (
            (211, status, f"SEED {self.args.seed}", RED if flow.hold else GREEN),
            (411, f"{flow.now:07.3f} s", f"SIM CLOCK    {speed:g}x", WHITE),
            (617, f"{active} / 3", "LOADED + MOVING", GREEN if active == 3 else WHITE),
            (829, f"{complete} / {len(flow.jobs)}", "FINISHED", WHITE),
            (994, f"{rejected}   /   {states['HOLD']}", "REJECT   /   HOLD", GOLD),
            (1182, f"{rate:.2f}", "OUT / SIM MIN", WHITE),
            (1368, f"{activity.longest:.2f} s", "LONGEST TRIPLE", GREEN),
        )
        for x, value, title, color in fields:
            cv2.line(canvas, (x - 20, 18), (x - 20, 64), LINE)
            label(canvas, x, 39, value, color, .73, 2, 155)
            label(canvas, x, 63, title, GRAY, .43)

    def _tools(self, canvas, flow, activity):
        for index, (name, (color, title, home)) in enumerate(ARMS.items()):
            x = 24 + index * 380
            job = flow.current.get(name)
            action = flow.scheduler.active.get(name)
            active = name in activity.working
            arm = flow.arms[name].arm
            if action and action.name != "park":
                near = any(token in action.name for token in ("insert", "grasp", "tip", "turn_over"))
                view = camera(arm.tcp + [0, 0, .003], .116 if near else .176, -22., -109.)
            else:
                station = STATIONS[home]
                view = camera([*station.xy, station.z + .01], .24, -32., -95.)
            canvas[576:833, x:x + 368] = PANEL
            canvas[576:579, x:x + 368] = color if active else LINE
            label(canvas, x + 12, 604, f"{name}   {title}", color, .53, 1)
            nameplate = f"{job.name}   {PARTS[job.recipe.name] if job.recipe else '...'}" if job else "IDLE"
            label(canvas, x + 250, 604, nameplate, WHITE, .53, 1)
            canvas[615:793, x:x + 368] = self.native.view(view, 368, 178)
            if active:
                canvas[622:646, x + 8:x + 119] = BG
                label(canvas, x + 15, 639, "IN MOTION", color, .48)
            stage = action.name if action else "WAIT / PATH" if name in flow.scheduler.waiting else "STANDBY"
            if name in flow.scheduler.queues:
                stage = "WAIT / " + flow.scheduler.queues[name][1]
            label(canvas, x + 12, 819, stage.replace("_", " ").upper(), WHITE, .49, 1, 232)
            label(canvas, x + 261, 819, f"{arm.aperture * 2000:4.1f} mm", GRAY, .48)
            sample = self.wrist
            if name == "R3" and sample and flow.now - sample["sim_s"] < .15:
                canvas[760:786, x + 8:x + 230] = BG
                label(canvas, x + 14, 778,
                      f"{sample['force_n']:.2f} N     {sample['torque_nm']:.3f} Nm", GOLD, .5)

    def _live_tray(self, flow, row, reference):
        """Never draw an old classification over a changed live image region."""
        if row["event"] == "uncertain":
            return annotate(reference, [], 384)
        current = self.native.capture("A")
        detections = []
        for pose in row["detections"]:
            x, y, w, h = pose["bbox"]
            before = reference[y:y + h, x:x + w]
            after = current[y:y + h, x:x + w]
            if np.mean(cv2.absdiff(before, after).max(axis=2) > 25) > .13:
                job = flow.current.get("R1")
                if pose["track"] == self.selected and job and job.owner == "R1":
                    continue
                pose = {**pose, "reason": "view changed"}
            detections.append(pose)
        return annotate(current, detections, 384, self.selected)

    def _evidence(self, canvas, flow):
        canvas[80:833, 1168:1576] = PANEL
        label(canvas, 1182, 108, "A   /   LIVE RGB", BLUE, .57)
        if self.supply:
            row, image = self.supply
            frame = self._live_tray(flow, row, image)
            label(canvas, 1358, 108, f"REF #{row['frame']:04d}    {row['sim_s']:.2f} s", GRAY, .46)
        else:
            frame = cv2.resize(self.native.capture("A"), (384, 384))
        canvas[122:506, 1180:1564] = frame
        label(canvas, 1181, 531, "BRG  Bearing     G18 / G22  Bevel gears", GRAY, .45)
        label(canvas, 1181, 554, "F  Front     B  Back     S  Side     ?  Uncertain", GRAY, .45)
        label(canvas, 1181, 586, self.message, GOLD if flow.hold else WHITE, .47, 1, 381)
        cv2.line(canvas, (1180, 602), (1564, 602), LINE)
        if self.station:
            row, image = self.station
            p = row.get("detections", [])
            canvas[644:819, 1180:1355] = annotate(image, p, 175)
            label(canvas, 1181, 631, f"{row['zone'].upper()}  /  #{row['frame']:04d}", GREEN, .46)
            info = "REINSPECT"
            if p:
                phase = p[0]["tooth_phase_rad"]
                info = f"{p[0]['face']}  {p[0]['quality']:.2f}"
                if phase is not None:
                    info += f"  {math.degrees(phase):+.1f} deg"
            canvas[797:819, 1180:1355] = BG
            label(canvas, 1185, 813, info, WHITE, .41, 1, 165)
        else:
            label(canvas, 1181, 631, "INSPECTION", GREEN, .49)
            label(canvas, 1181, 733, "Awaiting RGB", GRAY, .48)
        label(canvas, 1374, 631, "JOB QUEUE", GRAY, .5)
        for i, job in enumerate(flow.jobs):
            color = {"COMPLETE": GREEN, "REJECTED": GOLD, "HOLD": RED, "DEFERRED": GOLD,
                     "PENDING": GRAY, "SKIPPED_HOLD": RED}.get(job.state, WHITE)
            y = 655 + 23 * i
            label(canvas, 1374, y, job.name, color, .45)
            label(canvas, 1420, y, job.state, color, .44, 1, 142)

    def _overview(self, flow):
        view = self.native.view(self.native.main, 1128, 486)
        # The leaders refer only to calibrated workstations, never to stock.
        for key, station in STATIONS.items():
            point = self.native.screen_xy((*station.xy, station.z), 1128, 486)
            if point is None:
                continue
            x, y = point
            if not (24 <= x <= 1104 and 30 <= y <= 370):
                continue
            color = GREEN if key in flow.resources.holders else WHITE
            bottom = y + (104 if key.startswith("D") else 80 if key == "A" else 67)
            cv2.line(view, (x, y + 17), (x, bottom - 13), color, 1, cv2.LINE_AA)
            view[bottom - 13:bottom + 12, x - 17:x + 18] = BG
            label(view, x - 10 if len(key) > 1 else x - 4, bottom + 5, key, color, .51)
        return view

    def draw(self, flow, activity, status, speed, movie=False):
        canvas = np.empty((HEIGHT, WIDTH, 3), np.uint8)
        canvas[:] = BG
        self._header(canvas, flow, activity, status, speed)
        canvas[80:566, 24:1152] = self._overview(flow)
        mode = "PARALLEL" if flow.scheduler.parallel else "SERIAL"
        label(canvas, 40, 110, f"{mode}   /   {self.args.scenario.upper()}", WHITE, .5)
        finished = sorted(j.ended for j in flow.jobs if j.state == "COMPLETE")
        interval = f"{finished[-1] - finished[-2]:.2f} s" if len(finished) > 1 else "--"
        label(canvas, 873, 110, f"LAST OUTPUT INTERVAL   {interval}", WHITE, .49)
        self._tools(canvas, flow, activity)
        self._evidence(canvas, flow)
        for i, key in enumerate(("A", "I", "C", "B", "D1", "D2", "D3", "X12", "X23")):
            x = 24 + i * 173
            holder = flow.resources.holders.get(key)
            value = flow.slots[key].state if key in flow.slots else holder or "FREE"
            canvas[847:895, x:x + 164] = PANEL
            label(canvas, x + 10, 877, key, WHITE, .56)
            occupied = holder or value not in ("FREE", "EMPTY")
            label(canvas, x + 54, 877, value, GOLD if occupied else GRAY, .46)
        if flow.hold:
            label(canvas, 24, 932, "HOLD    " + flow.hold, RED, .58, 1, 1070)
        elif movie:
            label(canvas, 24, 932,
                  "Live feed with last scan labels.  CHECK = view changed.   /   Inspection panel shows the last decision frame.",
                  GRAY, .5)
        else:
            label(canvas, 24, 932,
                  "SPACE  Run / pause      N  Step      X  Stop      R  Reset      [ ]  Speed      Left / Right  Next seed      0  Camera      ESC  Exit",
                  GRAY, .51, 1, 1310)
        label(canvas, 1362, 932, "SIMULATION ONLY", GOLD, .55, 1)
        return canvas
