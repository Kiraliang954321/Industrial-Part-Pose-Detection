"""Owner-thread MuJoCo rendering for the native window and offscreen film."""

import glfw
import mujoco as mj
import numpy as np


def camera(target, distance, elevation, azimuth=90.):
    view = mj.MjvCamera()
    view.type = mj.mjtCamera.mjCAMERA_FREE
    view.lookat[:] = target
    view.distance, view.elevation, view.azimuth = distance, elevation, azimuth
    return view


class Native:
    """One GL context. Physics, camera pixels and interaction stay on its owner."""

    def __init__(self, cell, visible):
        self.cell = cell
        self.visible = visible
        self.window = self.context = None
        self.mouse = None
        self.reset_view()

    def reset_view(self):
        self.main = camera((0., -.12, 1.08), 1.73, -40., -90.)

    def __enter__(self):
        if not glfw.init():
            raise RuntimeError("cannot start GLFW")
        try:
            glfw.window_hint(glfw.VISIBLE, int(self.visible))
            self.window = glfw.create_window(1440, 864, "MAC-V2  |  Three Panda workcell", None, None)
            if not self.window:
                raise RuntimeError("cannot create native GL window")
            glfw.make_context_current(self.window)
            glfw.swap_interval(0)
            glfw.set_cursor_pos_callback(self.window, self._drag)
            glfw.set_scroll_callback(self.window, self._scroll)
            self.context = mj.MjrContext(self.cell.model, mj.mjtFontScale.mjFONTSCALE_100)
            mj.mjr_resizeOffscreen(1152, 640, self.context)
            self.scene = mj.MjvScene(self.cell.model, maxgeom=10000)
            self.options = mj.MjvOption()
            self.options.geomgroup[3] = 0
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        if self.context:
            self.context.free()
        if self.window:
            glfw.destroy_window(self.window)
        glfw.terminate()

    def _scroll(self, window, dx, dy):
        mj.mjv_moveCamera(self.cell.model, mj.mjtMouse.mjMOUSE_ZOOM, 0, -.06 * dy, self.main)

    def _drag(self, window, x, y):
        px, py = self.mouse or (x, y)
        self.mouse = (x, y)
        if glfw.get_mouse_button(window, glfw.MOUSE_BUTTON_LEFT):
            action = mj.mjtMouse.mjMOUSE_ROTATE_H
        elif glfw.get_mouse_button(window, glfw.MOUSE_BUTTON_RIGHT):
            action = mj.mjtMouse.mjMOUSE_MOVE_V
        else:
            return
        h = max(glfw.get_window_size(window)[1], 1)
        mj.mjv_moveCamera(self.cell.model, action, (x - px) / h, (y - py) / h, self.main)

    def view(self, view, width, height):
        mj.mjr_setBuffer(mj.mjtFramebuffer.mjFB_OFFSCREEN, self.context)
        mj.mjv_updateScene(self.cell.model, self.cell.data, self.options, None, view,
                           mj.mjtCatBit.mjCAT_ALL, self.scene)
        rect = mj.MjrRect(0, 0, width, height)
        mj.mjr_render(rect, self.scene, self.context)
        rgb = np.empty((height, width, 3), np.uint8)
        mj.mjr_readPixels(rgb, None, rect, self.context)
        return np.ascontiguousarray(rgb[::-1, :, ::-1])

    def capture(self, name):
        fixed = mj.MjvCamera()
        fixed.type = mj.mjtCamera.mjCAMERA_FIXED
        fixed.fixedcamid = self.cell.model.camera(name).id
        return self.view(fixed, self.cell.size, self.cell.size)

    def screen_xy(self, xyz, width, height):
        """Project a fixed station into the most recently rendered perspective view."""
        left, right = self.scene.camera
        offset = xyz - (left.pos + right.pos) * .5
        depth = offset @ left.forward
        if depth <= left.frustum_near:
            return None
        scale = height * left.frustum_near / ((left.frustum_top - left.frustum_bottom) * depth)
        return (round(width / 2 + scale * (offset @ np.cross(left.forward, left.up))),
                round(height / 2 - scale * (offset @ left.up)))

    def present(self, frame):
        import cv2

        width, height = glfw.get_framebuffer_size(self.window)
        if not width or not height:
            return
        scale = min(width / frame.shape[1], height / frame.shape[0])
        w, h = max(1, int(scale * frame.shape[1])), max(1, int(scale * frame.shape[0]))
        pixels = cv2.resize(frame, (w, h), interpolation=cv2.INTER_LINEAR)
        mj.mjr_setBuffer(mj.mjtFramebuffer.mjFB_WINDOW, self.context)
        mj.mjr_rectangle(mj.MjrRect(0, 0, width, height), .03, .04, .06, 1.)
        rect = mj.MjrRect((width - w) // 2, (height - h) // 2, w, h)
        mj.mjr_drawPixels(pixels[::-1, :, ::-1].flatten(), None, rect, self.context)
        glfw.swap_buffers(self.window)
