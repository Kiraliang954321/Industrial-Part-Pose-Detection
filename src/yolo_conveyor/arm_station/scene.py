"""Kinematic replay fixture. Only stamped BGR leaves the camera boundary."""

import cv2

from ..bearing_replay.contracts import FramePacket, SourceStamp
from ..bearing_replay.render import draw_bearing

CASES = (
    "normal",
    "front",
    "wrong_part",
    "occluded",
    "uncertain",
    "stale",
    "expired",
    "outside",
    "timeout",
    "action_failure",
    "stuck",
)


class Scene:
    def __init__(self, case, source_id):
        if case not in CASES:
            raise ValueError("unknown scenario")
        self.case = case
        self.source_id = source_id
        self.face = "front" if case == "front" else "back"
        self.now = 10.0
        self.frame = 0
        self.held = False
        self.placed = False

    def stamp(self):
        return SourceStamp(self.source_id, self.frame, self.now)

    def acquire(self, count, *, timeout_s):
        if count != 3 or timeout_s < 0.15:
            raise TimeoutError("simulation capture deadline")
        packets = []
        for i in range(count):
            self.frame += 1
            self.now += 0.05
            face = "front" if self.case == "uncertain" and i == 1 else self.face
            frame = draw_bearing(face, 0, 15000 + self.frame)
            if self.case == "wrong_part":
                frame[:] = 224
                cv2.rectangle(frame, (94, 100), (162, 156), (82, 85, 88), -1)
            elif self.case == "occluded":
                frame[:, 130:] = 224
            elif self.case == "outside":
                frame = cv2.warpAffine(
                    frame,
                    cv2.getRotationMatrix2D((128, 128), 0, 1) + [[0, 0, 25], [0, 0, 0]],
                    (256, 256),
                    borderValue=(224, 224, 224),
                )
            stamp = self.stamp()
            if self.case == "stale" and self.placed:
                stamp = SourceStamp(self.source_id, i, i * 0.05)
            elif self.case == "expired":
                stamp = SourceStamp(self.source_id, self.frame, self.now - 5)
            packets.append(
                FramePacket(stamp, frame, "synthetic-camera", "", self.frame, self.now)
            )
        return packets

    def completed(self, action):
        if action == "grasp":
            if self.case == "action_failure":
                raise ValueError("simulated_grasp_failed")
            self.held = True
        elif action == "correct" and self.held and self.case != "stuck":
            self.face = "front" if self.face == "back" else "back"
        elif action == "place":
            if not self.held:
                raise ValueError("no_simulated_part_held")
            self.held, self.placed = False, True
