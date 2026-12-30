"""Synchronous native transport, with uniformly sampled uncut H.264 output."""

import time
from contextlib import contextmanager

import cv2
import glfw

from ..motion import MotionFault
from ..recording import write_json
from .dashboard import HEIGHT, WIDTH, Dashboard
from .native import Native

FPS = 24


class Controls:
    def __init__(self, seed, speed):
        self.seed = seed
        self.speed = speed
        self.paused = True
        self.steps = 0
        self.finished = False
        self.stop = self.exit = self.restart = False
        self.dirty = True

    def key(self, key):
        self.dirty = True
        if key == glfw.KEY_ESCAPE:
            self.exit = True
        elif key == glfw.KEY_X:
            self.stop = True
        elif key == glfw.KEY_SPACE and not self.finished:
            self.paused = not self.paused
            self.steps = 0
        elif key == glfw.KEY_N and self.paused and not self.finished:
            self.steps += 1
        elif key in (glfw.KEY_LEFT_BRACKET, glfw.KEY_RIGHT_BRACKET):
            self.speed = min(16, max(.125, self.speed * (2 if key == glfw.KEY_RIGHT_BRACKET else .5)))
        elif self.paused or self.finished:
            if key in (glfw.KEY_LEFT, glfw.KEY_RIGHT):
                self.seed = max(0, self.seed + (1 if key == glfw.KEY_RIGHT else -1))
            if key == glfw.KEY_R:
                self.restart = True

    def advance(self):
        if self.exit or self.stop or self.restart:
            raise MotionFault("operator reset" if self.restart else "operator stop")
        if self.steps:
            self.steps -= 1
            return True
        return not self.paused


class Movie:
    def __init__(self, args):
        import imageio_ffmpeg

        self.path = args.output
        self.speed = args.video_speed
        self.writer = imageio_ffmpeg.write_frames(
            str(self.path / "workcell.mp4"), (WIDTH, HEIGHT), fps=FPS, quality=8,
            codec="libx264", pix_fmt_in="bgr24", output_params=["-preset", "veryfast",
                                                               "-threads", "3", "-movflags", "+faststart"])
        self.writer.send(None)
        self.count = 0
        self.best = 0.
        self.pictures = {}
        self.marks = {}

    def due(self, now):
        return now + 1e-8 >= self.count * self.speed / FPS

    def capture(self, dashboard, flow, activity, status):
        frame = dashboard.draw(flow, activity, status, self.speed, movie=True)
        self.writer.send(frame)
        marker = None
        if dashboard.selected and "feed" not in self.pictures:
            marker = "feed"
        if activity.open_interval and activity.open_interval["duration_s"] > self.best:
            self.best = activity.open_interval["duration_s"]
            marker = "concurrent"
        orient = flow.scheduler.active.get("R2")
        if (orient and orient.name == "I_tip" and orient.cursor > len(orient.targets) * .44
                and "recovery" not in self.pictures):
            marker = "recovery"
        if (orient and orient.name == "C_turn_over" and "turnover" not in self.pictures
                and orient.cursor > len(orient.targets) * .39):
            marker = "turnover"
        insert = flow.scheduler.active.get("R3")
        if (insert and insert.name.endswith("_insert") and insert.cursor > len(insert.targets) * .87
                and "insertion" not in self.pictures):
            marker = "insertion"
        if marker:
            self.pictures[marker] = frame
            self.marks[marker] = {"frame_index": self.count, "sim_s": flow.now}
        self.count += 1

    def close(self):
        self.writer.close()
        for name, image in self.pictures.items():
            if not cv2.imwrite(str(self.path / f"{name}.png"), image):
                raise OSError(f"could not save {name} still")
        write_json(self.path / "movie.json", {"fps": FPS, "frames": self.count, "speed": self.speed,
                                             "size": [WIDTH, HEIGHT], "stills": self.marks})


class Display:
    def __init__(self, native, args):
        self.native = native
        self.panel = Dashboard(native, args)
        self.controls = Controls(args.seed, args.speed)
        self.movie = Movie(args) if args.record else None
        self.visible = args.viewer
        self.next_draw = self.next_poll = 0.
        self.status = "RUNNING"
        self.origin = time.perf_counter()
        if self.visible:
            glfw.set_key_callback(native.window, self._key)

    def _key(self, window, key, scancode, action, mods):
        if action != glfw.PRESS:
            return
        if key == glfw.KEY_0:
            self.native.reset_view()
        self.controls.key(key)
        self.origin = time.perf_counter() - self.flow.now / self.controls.speed

    def _paint(self):
        c = self.controls
        status = "PAUSED" if c.paused and not c.finished else self.status
        frame = self.panel.draw(self.flow, self.activity, status, c.speed)
        glfw.set_window_title(self.native.window,
                              f"{self.panel.title}    {status}    |    Next seed {c.seed}   (R to restart)")
        self.native.present(frame)
        self.next_draw = time.perf_counter() + .030
        c.dirty = False

    def _poll(self):
        glfw.poll_events()
        if glfw.window_should_close(self.native.window):
            self.controls.exit = True
        self.next_poll = time.perf_counter() + .010

    def before_step(self):
        c = self.controls
        now = time.perf_counter()
        if now < self.next_poll and not c.paused:
            return
        while True:
            self._poll()
            if c.dirty or time.perf_counter() >= self.next_draw:
                self._paint()
            if c.advance():
                ahead = self.origin + self.flow.now / c.speed - time.perf_counter()
                if c.paused or ahead < .002:
                    if ahead < -.1:
                        self.origin -= ahead
                    return
                glfw.wait_events_timeout(min(.010, ahead))
                continue
            glfw.wait_events_timeout(.025)

    def attach(self, flow, journal):
        self.flow, self.activity = flow, journal.activity

        def collect(row):
            journal.event(row)
            self.panel.notice(row, journal.vision.views)

        def tick(segments):
            self.activity.sample(flow, segments)
            if self.movie and self.movie.due(flow.now):
                self.movie.capture(self.panel, flow, self.activity, self.status)

        flow.sink = collect
        flow.clock.tick = tick
        if self.movie:
            self.movie.capture(self.panel, flow, self.activity, self.status)
        if self.visible:
            flow.clock.before_step = self.before_step

    def finish(self):
        self.status = "HOLD" if self.flow.hold else "FINISHED"
        if self.movie:
            self.movie.capture(self.panel, self.flow, self.activity, self.status)
            self.movie.close()
            self.movie = None
        if self.visible:
            self.controls.finished = True
            self.controls.dirty = True
            while not (self.controls.exit or self.controls.restart):
                self._poll()
                if self.controls.dirty or time.perf_counter() >= self.next_draw:
                    self._paint()
                glfw.wait_events_timeout(.035)
        return self.controls.seed if self.controls.restart else None


@contextmanager
def display(cell, args):
    if not (args.viewer or args.record):
        yield None
        return
    with Native(cell, args.viewer) as native:
        screen = Display(native, args)
        try:
            yield screen
        finally:
            if screen.movie:
                screen.movie.close()
