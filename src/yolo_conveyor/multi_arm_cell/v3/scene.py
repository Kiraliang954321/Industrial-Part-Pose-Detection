"""V3 construction. Randomization and initial labels stay outside control."""

import xml.etree.ElementTree as ET

import numpy as np

from ..v2.scene import Cell as BaseCell
from ..v2.scene import Spec, batch
from .advanced_pose_scene import advanced_stock, prepare
from .assembly import add_locators
from .pose_scene import initialize


def stock(args):
    if args.scenario in ("incline", "stack"):
        return advanced_stock(args)
    if args.scenario == "single":
        return (Spec(args.recipe, args.face),)
    if args.scenario == "complex":
        items = [Spec("gear", "side"), Spec("bearing", "back"), Spec("gear_l", "front"),
                 Spec("gear", "back"), Spec("bearing", "front"), Spec("gear_l", "back"),
                 Spec("bearing", "side"), Spec("gear", "front")][:args.count]
        np.random.default_rng(args.seed).shuffle(items)
        return (*items, Spec("unknown", "front"))
    return batch(args.count, args.scenario, args.seed)


class Cell(BaseCell):
    def __init__(self, assets, parts, seed, *, wrong_phase=False, shaft_offset=0.,
                 process="standard", datum=False, baseline=False, clearance_um=25.):
        self.process, self.datum, self.baseline = process, datum, baseline
        self.clearance_um = clearance_um
        self.wrong_phase = wrong_phase
        super().__init__(assets, parts, seed, shaft_offset=shaft_offset)

    def build_xml(self, parts, rng, shaft_offset):
        root = ET.fromstring(super().build_xml(parts, rng, shaft_offset))
        root.set("model", "MAC-V3")
        add_locators(root, parts, wrong_phase=self.wrong_phase, process=self.process)
        if self.datum:
            from .datum import mark
            mark(root, parts)
        if self.process in ("press", "thread", "precision"):
            from .joining import tooling
            tooling(root, self.process, self.clearance_um)
        self.placement = prepare(root, parts, rng, datum=self.datum)
        return ET.tostring(root, encoding="unicode")

    def _initialize(self, parts, rng):
        initialize(self, parts, self.placement)
        del self.placement
