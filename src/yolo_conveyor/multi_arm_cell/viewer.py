"""MuJoCo's native viewer reads snapshots of the single physics state."""

import sys
import time
from queue import Empty, Queue, SimpleQueue
from threading import Thread

import cv2
import glfw
import mujoco
from mujoco import viewer

from .motion import MotionFault


class Interactive:
    def __init__(self, cell, speed):
        self.cell = cell
        self.speed = speed
        self.shadow = mujoco.MjData(cell.model)
        self.keys = SimpleQueue()
        self.paused = True
        self.request = None
        self.seed = None
        self.next_draw = 0.
        self.anchor = (time.perf_counter(), 0.)
        self.handle = None
        self.thread = None

    def _launch(self):
        options = {"key_callback": self.keys.put, "show_left_ui": False, "show_right_ui": False}
        if sys.platform == "darwin":
            return viewer.launch_passive(self.cell.model, self.shadow, **options)
        ready = Queue(maxsize=1)

        def render():
            try:
                # In the pinned MuJoCo version, launch_passive makes an unjoinable
                # daemon. Keep its render thread so GLFW teardown finishes before
                # the model, snapshot and Python interpreter are released.
                viewer._launch_internal(self.cell.model, self.shadow, run_physics_thread=False,
                                        handle_return=ready, **options)
            except (mujoco.FatalError, RuntimeError, ValueError, OSError) as exc:
                if ready.empty():
                    ready.put(exc)

        self.thread = Thread(target=render, name="MAC-V1 native viewer", daemon=True)
        self.thread.start()
        try:
            handle = ready.get(timeout=20)
        except Empty as exc:
            raise RuntimeError("MuJoCo viewer did not start") from exc
        if isinstance(handle, Exception):
            self.thread.join()
            raise handle
        return handle

    def __enter__(self):
        # The fixed RGB renderer and passive viewer both use GLFW on Windows.
        # Create the offscreen window before starting the native render thread.
        self.cell.open_renderer()
        mujoco.mj_copyData(self.shadow, self.cell.model, self.cell.data)
        self.handle = self._launch()
        with self.handle.lock():
            self.handle.cam.lookat[:] = (0., -.10, .96)
            self.handle.cam.distance = 3.3
            self.handle.cam.azimuth = 102
            self.handle.cam.elevation = -26
            self.handle.opt.geomgroup[3] = 0
        return self

    def __exit__(self, *_):
        try:
            # The renderer belongs to the caller thread; release its window
            # before the passive GUI releases the shared GLFW resources.
            self.cell.close_renderer()
        finally:
            self.handle.close()
            if self.thread is not None:
                self.thread.join()

    def new_episode(self, seed):
        self.seed = seed
        self.request = None
        self.paused = True
        self.anchor = (time.perf_counter(), 0.)

    def _keys(self, now, finished=False):
        one_step = False
        while True:
            try:
                key = self.keys.get_nowait()
            except Empty:
                break
            if key == glfw.KEY_SPACE and not finished:
                self.paused = not self.paused
                self.anchor = (time.perf_counter(), now)
            elif key == glfw.KEY_N and self.paused and not finished:
                one_step = True
            elif key == glfw.KEY_X and not finished:
                self.request = "STOP"
            elif key == glfw.KEY_R and (self.paused or finished):
                self.request = "RESET"
            elif key == glfw.KEY_ENTER and finished:
                self.request = "NEXT"
            elif key in (glfw.KEY_LEFT_BRACKET, glfw.KEY_RIGHT_BRACKET):
                factor = .8 if key == glfw.KEY_LEFT_BRACKET else 1.25
                self.speed = min(8., max(.25, self.speed * factor))
                self.anchor = (time.perf_counter(), now)
        if not self.handle.is_running():
            self.request = "CLOSE"
        return one_step

    def _draw(self, flow, recorder, status):
        now = time.perf_counter()
        if now < self.next_draw:
            return
        self.next_draw = now + 1 / 30
        labels = ["MAC-V1", "Mode", "Seed", "Simulation", "Job", "Custody", "Buffers",
                  "Collected", "Holds", *recorder.stages]
        values = [status, flow.source.mode, str(self.seed), f"{flow.now:.2f}s  {self.speed:.2f}x",
                  flow.job, flow.owner, "  ".join(f"{k} {v.state}" for k, v in flow.slots.items()),
                  str(recorder.collected), str(recorder.holds), *recorder.stages.values()]
        if flow.events and flow.events[-1]["event"] == "hold":
            labels.append("Hold reason")
            values.append(flow.events[-1]["reason"][:105])
        grid = mujoco.mjtGridPos
        font = mujoco.mjtFontScale.mjFONTSCALE_100
        self.handle.set_texts([
            (font, grid.mjGRID_TOPLEFT, "\n".join(labels), "\n".join(values)),
            (font, grid.mjGRID_BOTTOMLEFT, "Space start/pause  N step  X stop  R reset",
             "[ ] speed  Enter next after result"),
        ])
        if recorder.image is not None:
            size = min(248, max(80, self.handle.viewport.width // 4))
            rect = mujoco.MjrRect(self.handle.viewport.width - size - 16, 17, size, size)
            rgb = cv2.cvtColor(cv2.resize(recorder.image, (size, size)), cv2.COLOR_BGR2RGB)
            self.handle.set_images((rect, rgb))
        else:
            self.handle.clear_images()
        with self.handle.lock():
            mujoco.mj_copyData(self.shadow, self.cell.model, self.cell.data)
        self.handle.sync(state_only=True)

    def tick(self, flow, recorder):
        while True:
            step = self._keys(flow.now)
            self._draw(flow, recorder, "PAUSED" if self.paused else "RUNNING")
            if self.request is not None:
                raise MotionFault(f"viewer_{self.request.lower()}")
            if step or not self.paused:
                break
            time.sleep(.013)
        if not self.paused:
            wall, sim = self.anchor
            wait = wall + (flow.now - sim) / self.speed - time.perf_counter()
            if wait > .001:
                time.sleep(min(.01, wait))

    def result(self, flow, recorder, jobs):
        if self.request == "RESET":
            return "RESET"
        if self.request == "CLOSE":
            return "CLOSE"
        self.request = None
        self.paused = True
        completed = sum(job["outcome"] == "COMPLETE" and job["physical"].get("assembled", False)
                        and job["physical"].get("collected", False) for job in jobs)
        status = f"Verified result  {completed}/{len(jobs)}"
        while self.request is None:
            self._keys(flow.now, finished=True)
            self._draw(flow, recorder, status)
            time.sleep(.02)
        return self.request
