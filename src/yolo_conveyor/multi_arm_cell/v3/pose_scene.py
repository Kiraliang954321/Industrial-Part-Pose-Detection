"""Free parts on horizontal stock or a physical inclined loading shoe."""

import math
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from ..scene import _vector
from ..v2.recipes import RECIPES, TABLE_Z
from ..v2.scene import _scatter


def _rotation(yaw, angle):
    q = np.empty(4)
    mujoco.mju_mulQuat(q, np.array([math.cos(yaw / 2), 0., 0., math.sin(yaw / 2)]),
                       np.array([math.cos(angle / 2), math.sin(angle / 2), 0., 0.]))
    return q


def shoe_height(radius, slope):
    return (radius + .004) * math.cos(slope) + .010 * math.sin(slope)


def prepare(root, parts, rng):
    placements = []
    for i, (part, xy) in enumerate(zip(parts, _scatter(rng, parts), strict=True)):
        yaw = rng.uniform(-math.pi, math.pi)
        recipe = RECIPES.get(part.recipe)
        if part.face in ("tilt6", "tilt10") and recipe and recipe.teeth:
            slope = math.radians(int(part.face[4:]))
            tilt = math.pi / 2 - slope
            height = shoe_height(recipe.radius, slope)
            offset = (recipe.radius + .002) * math.sin(slope)
            center = xy - offset * np.array([-math.sin(yaw), math.cos(yaw)])
            z = TABLE_Z + .002 * math.cos(slope) + .010 * math.sin(slope)
            ET.SubElement(root.find("worldbody"), "geom", name=f"shoe_{i}", type="box",
                          pos=_vector([*center, z]), size=".009 .010 .002",
                          quat=_vector(_rotation(yaw, -slope)), friction="1 .005 .0001",
                          rgba=".23 .68 .81 1")
        else:
            tilt = {"front": 0., "back": math.pi, "side": math.pi / 2}[part.face]
            height = .012 if recipe is None else recipe.height / 2
            if part.face == "side":
                height = recipe.radius
        q = _rotation(yaw, tilt)
        if recipe and recipe.teeth and part.face in ("side", "tilt6", "tilt10"):
            # Start above a barrel facet rather than balancing on a vertex.
            mujoco.mju_mulQuat(q, q.copy(), _rotation(math.pi / (4 * recipe.teeth), 0.))
        placements.append([*xy, TABLE_Z + height + .0004, *q])
    return placements


def initialize(cell, parts, placement):
    for arm in cell.arms.values():
        arm.reset()
    for address, pose in zip(cell.free_joints, placement, strict=True):
        cell.data.qpos[address:address + 7] = pose
    mujoco.mj_forward(cell.model, cell.data)
