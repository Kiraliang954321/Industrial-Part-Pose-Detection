"""Read-only V3 overlays, live controls and event-driven stills."""

import math
from contextlib import contextmanager

import cv2
import numpy as np

from ..config import BASE_X, BASE_Y, TABLE_Z
from ..v2.dashboard import ARMS, BG, BLUE, GOLD, GREEN, WHITE, Dashboard, label
from ..v2.native import Native, camera
from ..v2.recipes import STATIONS, quarantine
from ..v2.viewer import Display


class Panel(Dashboard):
    title = "MAC-V3"
    last_pose = "Waiting for stable RGB"
    seats = 0
    blocked = 0
    measurement = ""

    def notice(self, row, images):
        super().notice(row, images)
        kind = row["event"]
        if kind == "datum":
            self.measurement = f"{row['zone']}  6D  yaw {row['yaw_deg']:+.2f} deg   RMS {row['rms_px']:.2f} px"
        elif kind == "thread_sample":
            self.measurement = f"SPINDLE  {row['angle_rad']/math.tau:.2f} rev   {row['advance_mm']:.3f} mm"
        elif kind == "force_sample":
            self.measurement = f"WRIST  {row['axial_n']:.3f} N   gap {row['gap_mm']:.3f} mm"
        elif kind == "pressed":
            self.measurement = f"PRESS  total deflection {sum(row['compression_um']):.1f} um"
        elif kind == "mesh_sample":
            self.measurement = f"GEARS  {row['driver_rad']:.2f} / {row['follower_rad']:.2f} rad"
        if kind in ("selected", "observation"):
            pose = row["estimate"]
            axis = pose["axis"]
            tilt = math.degrees(math.acos(min(1., abs(axis[2])))) if axis else None
            desc = f"{tilt:.1f} deg" if tilt is not None else "?"
            self.last_pose = (f"{row['job']}  {row.get('zone', 'A')} RGB   /   {pose['recipe']} "
                              f"{pose['face']}   /   tilt {desc}   /   fit {pose['quality']:.2f}")
        self.seats += kind == "assembly"
        self.blocked += kind == "blocked"

    def _overview(self, flow):
        frame = super()._overview(flow)
        project = self.native.screen_xy
        # Show task sectors through the actual calibrated stations. These
        # guides are neither swept-volume certificates nor controller input.
        for arm, zones in (("R1", "AI"), ("R2", "ICB"), ("R3", ("B", "D1", "D2", "D3"))):
            color = ARMS[arm][0]
            origin = project((BASE_X[arm], BASE_Y, TABLE_Z), 1128, 486)
            if origin and 20 < origin[0] < 1100 and 40 < origin[1] < 410:
                x, y = origin
                label(frame, x - 11, y - 28, arm, color, .56, 2)
                for key in zones:
                    station = STATIONS[key]
                    end = project((*station.xy, station.z), 1128, 486)
                    if end:
                        for point in np.linspace(origin, end, 19)[3:-2]:
                            cv2.circle(frame, tuple(point.astype(int)), 1, color, -1)
        for arm in ("R2", "R3"):
            xy = np.add(quarantine(arm, 0).xy, (.09, .03))
            point = project((*xy, TABLE_Z), 1128, 486)
            if point:
                label(frame, point[0] - 10, point[1], "Q" + arm[-1], GOLD, .45)
        for key in ("A", "I"):
            pos = flow.cell.model.cam_pos[flow.cell.model.camera(key).id]
            point = project(pos, 1128, 486)
            if point and 10 < point[0] < 1090 and 50 < point[1] < 410:
                x, y = point
                cv2.rectangle(frame, (x-9, y-6), (x+9, y+6), BLUE, 1)
                cv2.circle(frame, (x, y), 4, BLUE)
                label(frame, x + 13, y + 5, key, BLUE, .44)
        frame[:40, :] = BG
        frame[452:, :] = BG
        label(frame, 16, 475, "D1  SHAFT    D2 / D3  INDEXED     B  BUFFER     C  TURN     I  INSPECT + TIP     A  FEED     Q  REJECT", WHITE, .45)
        label(frame, 312, 30, self.last_pose, GREEN, .49, max_width=500)
        label(frame, 853, 475, f"SEATED {self.seats}     BLOCKED {self.blocked}", GOLD, .48)
        return frame

    def draw(self, flow, activity, status, speed, movie=False):
        canvas = super().draw(flow, activity, status, speed, movie)
        if self.measurement:
            # Dedicated single-part processes have no inter-output interval.
            canvas[80:120, 835:1152] = BG
            label(canvas, 844, 110, self.measurement, GOLD, .44, max_width=300)
        return canvas


def attach_stills(screen, pipeline, path):
    tick = pipeline.clock.tick
    seen = set()

    def capture(segments):
        tick(segments)
        active = screen.activity.working
        if "fixture" not in seen and pipeline.now >= 1.5:
            station = STATIONS["D2"]
            view = camera([*station.xy, station.z + .002], .082, -26., -35.)
            if not cv2.imwrite(str(path / "fixture.png"), screen.native.view(view, 960, 540)):
                raise OSError("could not save locator geometry")
            seen.add("fixture")
        stages = {s.name for s in segments if s.cursor >= len(s.targets) * .52}
        keys = []
        if pipeline.now >= 1.5:
            keys.append("layout")
        if len(active) == 3 and screen.activity.open_interval["duration_s"] >= .30:
            keys.append("triple")
        if "I_tip" in stages:
            keys.append("tip")
        for stage in stages:
            if stage.endswith(("_drive", "_thread", "_unscrew")):
                keys.append(stage)
            if "turn_over" in stage:
                keys.append("turn")
            if stage.endswith("_insert") and any(
                    s.name == stage and s.cursor >= len(s.targets) * .88 for s in segments):
                keys.append(stage)
        for key in keys:
            if key not in seen:
                image = screen.panel.draw(pipeline, screen.activity, "RUNNING", 1., movie=True)
                if not cv2.imwrite(str(path / f"{key}.png"), image):
                    raise OSError(f"could not save {key}")
                seen.add(key)
    pipeline.clock.tick = capture


@contextmanager
def display(cell, args):
    if not (args.viewer or args.record or args.stills):
        yield None
        return
    with Native(cell, args.viewer) as native:
        screen = Display(native, args)
        screen.panel = Panel(native, args)
        try:
            yield screen
        finally:
            if screen.movie:
                screen.movie.close()
