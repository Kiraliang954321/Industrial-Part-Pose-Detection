"""Re-observe a held part before the receiver enters the shared workspace."""

from dataclasses import dataclass, asdict
import xml.etree.ElementTree as ET

import numpy as np

from yolo_conveyor.held.geometry import triangulate

from ..handling import SIDE, TURNED
from ..observation import Uncertain
from ..scene import _camera
from ..v2.perception import _mask, _score
from ..v2.recipes import RECIPES, STATIONS
from ..v3.scene import Cell
from .handover import MEET, TARGET, Trial, check_pair, choose

VIEWS = ("meet_south", "meet_north")


class StereoCell(Cell):
    def build_xml(self, parts, rng, shaft_offset):
        root = ET.fromstring(super().build_xml(parts, rng, shaft_offset))
        for name, side in zip(VIEWS, (-1, 1)):
            _camera(root.find("worldbody"), name, MEET + [0, side * .16, .041], MEET, 25)
        return ET.tostring(root, encoding="unicode")


@dataclass(frozen=True)
class Reading:
    face: str
    dy_mm: float
    quality: float
    margin: float
    ray_gap_mm: float
    reprojection_px: float


def measure(images, cameras, recipe):
    """Fit both axial profiles using only two images and fixed calibrations."""
    masks = [_mask(im) & (im.max(axis=2) < 80) for im in images]
    fits = []
    for face, sign in (("front", 1.), ("back", -1.)):
        center = MEET.copy()
        for _ in range(3):
            a, b = [_score(mask, cam, recipe, center, sign, 75)
                    for mask, cam in zip(masks, cameras)]
            if min(a[0], b[0]) < .75:
                raise Uncertain("incomplete handover profile")
            try:
                center, gap, error = triangulate(cameras[0], a[1], cameras[1], b[1])
            except ValueError as exc:
                raise Uncertain("invalid stereo rays") from exc
            if not np.isfinite(center).all() or np.linalg.norm(center - MEET) > .012:
                raise Uncertain("handover profile outside search region")
        fits.append(((a[0] + b[0]) / 2, face, center, gap, error))
    (score, face, point, gap, error), second = sorted(fits, key=lambda f: -f[0])
    dx, dy, dz = (point - MEET) * 1000
    margin = score - second[0]
    if (score < .93 or margin < .02 or gap > .0004 or error > 2
            or abs(dx) > 1.5 or abs(dz) > 1.5 or abs(dy) > 8):
        raise Uncertain("ambiguous or out-of-range handover profile")
    return Reading(face, float(dy), score, margin, 1000 * gap, error)


class StereoTrial(Trial):
    """Fixed B experiment. Reuse the original air handshake, including all guards."""

    def inspect_donor(self, phase):
        frames = [self.cell.capture(name) for name in VIEWS]
        cameras = [self.cell.calibration(name) for name in VIEWS]
        result = measure(frames, cameras, self.recipe)
        self.event("stereo", phase=phase, **asdict(result))
        return result

    def dwell(self, label, *arms):
        super().dwell(label, *arms)
        if label != "donor":
            return
        before = self.inspect_donor("before")
        if abs(before.dy_mm) > .6:
            self.required = (self.a.arm,)
            self.run(self.a.move(MEET - [0, before.dy_mm / 1000, 0],
                                 stage="recenter", linear=True, speed_limit=.04))
            super().dwell("centered", self.a.arm)
            check_pair(self.cell, self.a, self.b, self.recipe)
            self.event("paired_path_clear")
        else:
            self.run(self.a.settle(.04, "frame_interval"))
        after = self.inspect_donor("after")
        if after.face != before.face or abs(after.dy_mm) > 1.2:
            raise Uncertain("unconfirmed handover correction")
        self.confirmed_face = after.face
        self.snapshot("verified")

    def execute(self, policy):
        if policy != "B":
            raise ValueError("stereo experiment requires fixed B")
        self.run(self.a.settle(.4, "ready"))
        pose = self.observe("A")
        self.recipe = RECIPES[pose.recipe]
        self.event("choice", branch=choose(policy, pose), face=pose.face)
        self.run(self.a.pick(pose.xyz, self.recipe, "A"))
        self.air(self.recipe)
        self.run(self.b.move(TARGET, SIDE, stage="side_carry"))
        flip = self.confirmed_face == "back"
        self.event("flip_decision", flip=flip, supply=pose.face, verified=self.confirmed_face)
        if flip:
            self.run(self.b.flip())
        self.run(self.b.place(STATIONS["C"], self.recipe, "C", TURNED if flip else SIDE))
        final = self.observe("C", self.recipe)
        if final.face != "front":
            raise Uncertain("C: correction not confirmed")
        self.run(self.b.pick(final.xyz, self.recipe, "C"))
        self.dwell("finish", self.b.arm)
