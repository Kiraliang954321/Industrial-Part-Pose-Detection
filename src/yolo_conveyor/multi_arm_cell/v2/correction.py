"""Geometry-driven side recovery and tooth indexing, using only fresh optical estimates."""

import math

import numpy as np

from yolo_conveyor.simulation.grasp_geometry import downward_rotation

from ..motion import DOWN, MotionFault
from ..observation import Uncertain
from .recipes import BEARING, RECIPES, STATIONS, TRAVEL_Z


def grasp_plan(motion, detection):
    """Select a feasible symmetric gripper branch before reserving a candidate."""
    recipe = RECIPES[detection.recipe]
    point = np.array(detection.xyz)
    rotations = [DOWN]
    if detection.face == "side":
        normal = np.array(detection.axis[:2])
        normal /= np.linalg.norm(normal)
        # Place the jaws across the cylindrical barrel and avoid the flange.
        point[:2] -= .002 * normal
        heading = math.atan2(normal[1], normal[0]) % math.pi
        rotations = [downward_rotation(heading), downward_rotation(heading + math.pi)]
    vertical = [[*point[:2], z] for z in np.linspace(TRAVEL_Z, point[2], 17)]
    for rotation in rotations:
        try:
            path = motion._plan(vertical, rotation)
            motion.preflight(path, recipe.opening)
        except MotionFault:
            continue
        return point, rotation
    raise MotionFault("no safe reach for this RGB candidate")


def tip_on_table(motion, pose, emit):
    """Use the closed fingertips to tip a standing flange onto the I platen."""
    if pose.recipe != BEARING.name or pose.face != "side":
        raise Uncertain("unsupported standing geometry")
    direction = np.asarray(pose.axis[:2])
    direction /= np.linalg.norm(direction)
    start = np.asarray(pose.xyz[:2]) + .028 * direction
    end = np.asarray(pose.xyz[:2]) - .011 * direction
    station = STATIONS["I"]
    if np.linalg.norm(np.subtract(pose.xyz[:2], station.xy)) > .012:
        raise Uncertain("insufficient tipping area")
    height = station.z + .0195
    yield from motion.move([*start, TRAVEL_Z], stage="I_tip_approach", opening=.0055)
    yield from motion.move([*start, height], stage="I_tip_lower", linear=True)
    yield from motion.settle(.3, "I_tip_tare")
    tare = motion.arm.wrench.copy()
    peak = 0.

    def monitor():
        nonlocal peak
        delta = motion.arm.wrench - tare
        force = float(np.linalg.norm(delta[:3]))
        peak = max(force, peak)
        if not np.isfinite(delta).all() or force > 10.:
            raise MotionFault("I: unexpected resistance during tipping")

    yield from motion.move([*end, height], stage="I_tip", duration=1.35, linear=True, guard=monitor)
    yield from motion.move([*end, TRAVEL_Z], stage="I_tip_withdraw", linear=True)
    yield from motion.park()
    emit("tipped", direction=direction.tolist(), peak_n=peak)


def index_rotation(pose):
    """Process datum at B is a tooth pointing along +X modulo one pitch."""
    if pose.face != "front" or pose.tooth_phase_rad is None:
        raise Uncertain("no observable crown phase")
    return downward_rotation(math.pi / 2 - pose.tooth_phase_rad)


def aligned(pose, degrees):
    if pose.face != "front":
        return False
    if not RECIPES[pose.recipe].teeth:
        return True
    return pose.tooth_phase_rad is not None and abs(pose.tooth_phase_rad) <= math.radians(degrees)
