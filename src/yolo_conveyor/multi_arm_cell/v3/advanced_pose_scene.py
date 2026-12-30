"""Construction of a tilted two-face cradle and unrestrained layered stock."""

import math
import xml.etree.ElementTree as ET

import cv2
import mujoco
import numpy as np

from ..scene import _camera, _vector
from ..v2.recipes import RECIPES, STATIONS, TABLE_Z
from ..v2.scene import Spec
from .pose_scene import _rotation
from .pose_scene import prepare as baseline


def advanced_stock(args):
    if args.scenario == "incline":
        if (args.count != 1 or args.recipe not in ("gear", "gear_l")
                or not 0 <= args.angle_deg <= (180 if args.datum else 90)):
            raise ValueError("incline needs a gear and a marked face above 90 degrees")
        return (Spec(args.recipe, f"cradle/{args.angle_deg}"),)
    if args.scenario != "stack" or not 2 <= args.count <= 6:
        raise ValueError("stack requires 2..6 parts")
    return tuple(Spec("gear", "layer/front")
                 if i % 3 and (i % 3 == 2 or i == args.count - 1)
                 else Spec("bearing", f"layer/{'front' if i % 2 == 0 else 'back'}")
                 for i in range(args.count))


def _incline(world, part, rng, datum):
    recipe = RECIPES[part.recipe]
    angle = math.radians(float(part.face.split("/")[1]))
    inverted = angle > math.pi / 2
    if inverted:
        angle = math.pi - angle
    yaw = rng.uniform(-math.pi, math.pi) if datum else 0.
    rotation = (cv2.Rodrigues(np.array([0., 0., yaw]))[0]
                @ cv2.Rodrigues(np.array([angle, 0., 0.]))[0])
    center = np.array([*STATIONS["A"].xy, TABLE_Z + .030]) + rng.uniform(
        [-.020, -.025, -.003], [.020, .025, .003])
    q = _rotation(yaw, angle)
    # Two perpendicular jaws support the underside of the hub and the
    # handling band. The free body starts with a small gap on both surfaces.
    for label, local, half in (
        ("hub", [0., 0., -recipe.height / 2 - .0022], [.006, .009, .002]),
        ("rim", [0., -recipe.radius - .0022, .001], [.006, .002, .003]),
    ):
        pos = center + rotation @ local
        ET.SubElement(world, "geom", name=f"cradle_{label}", type="box",
                      pos=_vector(pos), quat=_vector(q), size=_vector(half),
                      material="fixture", friction=".8 .005 .0001")
        # Keep the narrow supporting strut on the outside of each jaw.
        corner = pos + rotation @ [0., -half[1] + .0004, -half[2] + .0004]
        height = corner[2] - TABLE_Z
        ET.SubElement(world, "geom", name=f"strut_{label}", type="box",
                      pos=_vector([*corner[:2], TABLE_Z + height / 2]),
                      size=_vector([.005, .0004, height / 2]), quat=_vector(_rotation(yaw, 0.)),
                      material="fixture")
    part_q = np.empty(4)
    # Reverse the workpiece on the same jaw pair, keeping its rim supported.
    orientation = _rotation(yaw, angle + math.pi) if inverted else q
    mujoco.mju_mulQuat(part_q, orientation, _rotation(rng.uniform(-math.pi, math.pi), 0.))
    return [[*center, *part_q]]


def _layers(parts, rng):
    origin = np.add(STATIONS["A"].xy, rng.uniform(-.008, .008, 2))
    gap = rng.uniform(.041, .046) if len(parts) > 3 else 0.
    out = []
    for i, part in enumerate(parts):
        xy = origin + [0., (i // 3 - .5) * gap] + rng.uniform(-.0004, .0004, 2)
        z = TABLE_Z + i % 3 * RECIPES["bearing"].height + RECIPES[part.recipe].height / 2
        z += .0002 * (1 + i % 3)
        q = _rotation(rng.uniform(-math.pi, math.pi), math.pi if part.face.endswith("back") else 0.)
        out.append([*xy, z, *q])
    return out


def prepare(root, parts, rng, *, datum=False):
    if not parts or not parts[0].face.startswith(("cradle/", "layer/")):
        return baseline(root, parts, rng)
    world = root.find("worldbody")
    x, y = STATIONS["A"].xy
    _camera(world, "A_profile", (x + .40, y, TABLE_Z + .024), (x, y, TABLE_Z + .024), 20)
    if parts[0].face.startswith("cradle/"):
        return _incline(world, parts[0], rng, datum)
    return _layers(parts, rng)
