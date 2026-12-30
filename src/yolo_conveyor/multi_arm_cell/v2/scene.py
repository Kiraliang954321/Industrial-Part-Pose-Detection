"""Construction and initialization only. Free joints are never written during a run."""

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import mujoco
import numpy as np

from yolo_conveyor.annular.assets import annulus
from yolo_conveyor.simulation.panda_scene import panda_xml
from yolo_conveyor.simulation.robot_assets import audit_panda

from ..config import BASE_X, TABLE_Z
from ..robot import Robot
from ..scene import Cell as BaseCell
from ..scene import _attach_robots, _camera, _vector
from .recipes import (
    CAMERA_SIZE,
    HOLD_HEIGHT,
    MAX_COUNT,
    RECIPES,
    SEGMENTS,
    SHAFT_HEIGHT,
    STATIONS,
    TRAVEL_Z,
    TRAY_HALF,
    output,
    quarantine,
)


@dataclass(frozen=True)
class Spec:
    recipe: str
    face: str


def batch(count, scenario, seed):
    """Experimental inputs for world construction and post-run scoring only."""
    if not 1 <= count <= MAX_COUNT:
        raise ValueError(f"expected 1 to {MAX_COUNT} planned parts")
    cycle = (Spec("bearing", "front"), Spec("gear", "back"),
             Spec("bearing", "back"), Spec("gear_l", "front"),
             Spec("bearing", "front"), Spec("gear", "front"),
             Spec("bearing", "back"), Spec("gear_l", "back"))
    items = list(cycle[:count])
    if scenario == "side":
        items = [Spec("bearing", "side") for _ in items]
    if scenario == "complex":
        items[0] = Spec("bearing", "side")
    np.random.default_rng(seed).shuffle(items)
    if scenario == "complex":
        items.append(Spec("unknown", "front"))
    return tuple(items)


def _scatter(rng, parts, spacing=.057):
    # Uniform proposals with Euclidean exclusion, independent of stage order.
    center = np.asarray(STATIONS["A"].xy)
    packed = bool(parts and parts[-1].recipe == "unknown" and len(parts) > 1)
    stock = parts[:-1] if packed else parts
    for _ in range(50):
        points = []
        for _ in stock:
            for _ in range(200):
                point = center + rng.uniform(-1, 1, 2) * TRAY_HALF
                if all(np.linalg.norm(point - p) > spacing for p in points):
                    points.append(point)
                    break
            else:
                break
        if len(points) != len(stock):
            continue
        if not packed:
            return points
        # A tall unknown neighbour occludes a known part in one oblique view.
        # Choose a free side of a randomly placed piece, never a fixed nest.
        for i in rng.permutation(len(points)):
            if stock[i].face == "side" and any(p.face != "side" for p in stock):
                continue
            for sign in rng.permutation([-1, 1]):
                near = points[i] + (rng.uniform(-.004, .004), sign * rng.uniform(.040, .044))
                if np.all(abs(near - center) < TRAY_HALF) and all(
                        j == i or np.linalg.norm(near - p) > spacing for j, p in enumerate(points)):
                    return [*points, near]
    raise ValueError("unable to scatter parts in the calibrated tray")


def _teeth(asset, body, name, recipe, material):
    # Simplified radial crowns, visual only. The tapered core, handling band,
    # hub, support faces and through bore all have convex contact geometry.
    low, high, lower, upper, _ = recipe.bands[-1]
    half = .46 * math.pi / recipe.teeth
    for index in range(recipe.teeth):
        theta = index * 2 * math.pi / recipe.teeth
        vertices = []
        for z, radius in ((low, lower), (high, upper)):
            for r in (radius - .0006, radius + .0013):
                for angle in (theta - half, theta + half):
                    vertices.extend([r * math.cos(angle), r * math.sin(angle), z])
        mesh = f"{name}_tooth_{index}"
        ET.SubElement(asset, "mesh", name=mesh, vertex=_vector(vertices))
        ET.SubElement(body, "geom", type="mesh", mesh=mesh, material=material,
                      contype="0", conaffinity="0", mass="0")


def _part(asset, world, i, kind, rng):
    name = f"stock_{i}"
    # Disjoint scratch positions keep FK / IK free of workpiece contacts.
    body = ET.SubElement(world, "body", name=name, pos=f"{i * .07} 0 .35")
    ET.SubElement(body, "freejoint", name=f"{name}_free")
    shade = rng.uniform(.155, .213)
    metal = f"alloy_{i}"
    ET.SubElement(asset, "material", name=metal, rgba=_vector([.97 * shade, shade, 1.04 * shade, 1]),
                  specular=str(rng.uniform(.06, .18)), shininess=".16")
    if kind == "unknown":
        ET.SubElement(body, "geom", type="box", size=".012 .009 .012", material=metal, mass=".024")
        return
    recipe = RECIPES[kind]
    for band, (floor, ceiling, lower, upper, fraction) in enumerate(recipe.bands):
        annulus(asset, body, f"{name}_{band}", recipe.bore, lower, upper, floor, ceiling,
                segments=SEGMENTS, material=metal, mass=recipe.mass * fraction)
        # Four evenly spaced support lands per end. Recess the intervening
        # sectors by 0.12 mm to avoid 96 redundant co-planar table constraints.
        if band in (0, len(recipe.bands) - 1):
            for index, mesh in enumerate(asset.findall("mesh")[-SEGMENTS:]):
                if index % (SEGMENTS // 4):
                    vertices = np.fromstring(mesh.get("vertex"), sep=" ").reshape(8, 3)
                    if band == 0:
                        vertices[:4, 2] += .00012
                    else:
                        vertices[4:, 2] -= .00012
                    mesh.set("vertex", _vector(vertices.ravel()))
    if recipe.teeth:
        _teeth(asset, body, name, recipe, metal)


def _fixtures(world, shaft_offset):
    for name, station in STATIONS.items():
        if name == "A":
            continue
        height = station.z - TABLE_Z
        radius = {"I": .061, "C": .008, "B": .023}.get(name, .0085)
        ET.SubElement(world, "geom", name=f"support_{name}", type="cylinder",
                      pos=_vector([*station.xy, TABLE_Z + height / 2]), material="fixture",
                      size=f"{radius} {height / 2}", friction=".8 .004 .0001")
    for recipe in RECIPES.values():
        station = STATIONS[recipe.fixture]
        x, y = station.xy
        ET.SubElement(world, "geom", name=f"shaft_{recipe.fixture}", type="cylinder",
                      pos=_vector([x + shaft_offset, y, station.z + SHAFT_HEIGHT / 2]),
                      size=f"{recipe.shaft} {SHAFT_HEIGHT / 2}", material="spindle",
                      friction=".35 .005 .0001")
    for key, station, size, color in (
        ("feed", STATIONS["A"], (.146, .119), ".63 .74 .79 1"),
        ("bearings", output("flanged_bearing", 0), (.118, .056), ".29 .57 .59 1"),
        ("gears", output("bevel_gear", 0), (.118, .056), ".35 .46 .63 1"),
        ("q2", quarantine("R2", 0), (.115, .055), ".73 .34 .23 1"),
        ("q3", quarantine("R3", 0), (.115, .055), ".73 .34 .23 1"),
    ):
        # Painted table zones, flush with the physical tabletop.
        x, y = station.xy
        if key != "feed":
            x += .09
            y += .03
        ET.SubElement(world, "geom", name=key, type="box", pos=_vector((x, y, TABLE_Z - .00009)),
                      size=_vector((*size, .0001)), rgba=color, contype="0", conaffinity="0")


def _cameras(world):
    _camera(world, "overview", (0., -2.55, 2.75), (0., -.09, 1.02), 49)
    x, y = STATIONS["A"].xy
    _camera(world, "A", (x, y, TABLE_Z + .58), (x, y, TABLE_Z), 28)
    for view, direction in (("A_oblique", 1), ("A_reverse", -1)):
        _camera(world, view, (x, y + direction * .47, TABLE_Z + .216), (x, y, TABLE_Z + .009), 38)
    _camera(world, "A_cross", (x - .51, y, TABLE_Z + .114), (x, y, TABLE_Z + .009), 37)
    for zone, station in STATIONS.items():
        if zone == "A":
            continue
        x, y = station.xy
        z = station.z
        _camera(world, zone, (x, y, z + .178), (x, y, z), 29)
        _camera(world, f"{zone}_side", (x, y + .145, z + .045), (x, y, z + .008), 29)
        _camera(world, f"{zone}_alt", (x + .135, y + .055, z + .04), (x, y, z + .008), 29)
        if zone not in ("I", "C"):
            target = TRAVEL_Z if zone == "B" else z + HOLD_HEIGHT + .008
            for side, dx in (("left", -.087), ("right", .087)):
                _camera(world, f"{zone}_held_{side}", (x + dx, y + .145, target + .029),
                        (x, y, target), 26)


def _xml(assets, parts, rng, shaft_offset):
    root = ET.fromstring(panda_xml(assets, CAMERA_SIZE))
    root.set("model", "MAC-V2")
    world, asset = root.find("worldbody"), root.find("asset")
    base = world.find("body[@name='link0']")
    templates = {tag: root.find(tag) for tag in ("tendon", "equality", "actuator", "contact")}
    for section in templates.values():
        root.remove(section)
    world.clear()
    _attach_robots(root, world, base, templates)
    for pad in world.findall(".//geom"):
        if pad.get("name", "").endswith("thin_pad"):
            pad.set("condim", "6")
            pad.set("friction", "1 .005 .001")
    ET.SubElement(world, "geom", name="table", type="box", pos="0 -.04 .78",
                  size="1.30 .68 .02", material="surface", friction=".85 .01 .001")
    for i, x in enumerate((-.95, 0, .95)):
        light = rng.uniform(.43, .56)
        ET.SubElement(world, "light", name=f"light_{i}", pos=f"{x} -.2 1.9",
                      dir="0 .15 -1", diffuse=_vector([light] * 3),
                      specular=".11 .11 .11", castshadow="false")
    ET.SubElement(asset, "material", name="fixture", rgba=".28 .53 .63 1", specular=".03")
    ET.SubElement(asset, "material", name="spindle", rgba=".84 .49 .13 1", specular=".08")
    _fixtures(world, shaft_offset)
    world.find("geom[@name='feed']").set(
        "rgba", _vector((*rng.uniform((.52, .65, .71), (.68, .80, .90)), 1)))
    _cameras(world)
    for index, part in enumerate(parts):
        _part(asset, world, index, part.recipe, rng)
    return ET.tostring(root, encoding="unicode")


class Gripper(Robot):
    def gripping(self):
        """Tactile AND on the two loaded pads, including the wider gear."""
        contacts = self.data.contact
        touched = [set(), set()]
        wrench = np.empty(6)
        for channel, pad in enumerate(self.pads):
            for index in np.flatnonzero((contacts.geom1 == pad) | (contacts.geom2 == pad)):
                a, b = contacts.geom[index]
                other = int(b if a == pad else a)
                if other in self.cell.part_geoms:
                    mujoco.mj_contactForce(self.model, self.data, index, wrench)
                    if wrench[0] > .06:
                        touched[channel].add(int(self.model.geom_bodyid[other]))
        return bool(touched[0] & touched[1]) and .008 < self.aperture < .024


class Cell(BaseCell):
    def __init__(self, assets, parts, seed, *, shaft_offset=0.):
        self.size = CAMERA_SIZE
        self.asset_root = audit_panda(assets)
        rng = np.random.default_rng(seed)
        self.xml = self.build_xml(parts, rng, shaft_offset)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        self.arms = {name: Gripper(self, name) for name in BASE_X}
        self.parts = tuple(self.model.body(f"stock_{i}").id for i in range(len(parts)))
        self.free_joints = tuple(self.model.jnt_qposadr[self.model.body_jntadr[i]] for i in self.parts)
        self.part_geoms = set(np.flatnonzero(np.isin(self.model.geom_bodyid, self.parts)))
        self.by_body = {body: arm for arm in self.arms.values() for body in arm.bodies}
        self.robot_index = np.zeros(self.model.ngeom, dtype=np.int8)
        for i, arm in enumerate(self.arms.values(), start=1):
            self.robot_index[np.isin(self.model.geom_bodyid, tuple(arm.bodies))] = i
        self.table = self.model.geom("table").id
        self.support = {"A": self.table, **{
            zone: self.model.geom(f"support_{zone}").id for zone in STATIONS if zone != "A"
        }}
        self.renderer = None
        self._initialize(parts, rng)

    def build_xml(self, parts, rng, shaft_offset):
        return _xml(self.asset_root, parts, rng, shaft_offset)

    def _initialize(self, parts, rng):
        for arm in self.arms.values():
            arm.reset()
        for address, part, xy in zip(self.free_joints, parts, _scatter(rng, parts)):
            yaw = rng.uniform(-math.pi, math.pi)
            spin = np.array([math.cos(yaw / 2), 0., 0., math.sin(yaw / 2)])
            tilt = {"front": 0., "back": math.pi, "side": math.pi / 2}[part.face]
            height = .012 if part.recipe == "unknown" else RECIPES[part.recipe].height / 2
            if part.face == "side":
                height = RECIPES[part.recipe].radius
            q = np.empty(4)
            mujoco.mju_mulQuat(q, spin, np.array([math.cos(tilt / 2), math.sin(tilt / 2), 0., 0.]))
            self.data.qpos[address:address + 7] = [*xy, TABLE_Z + height + .0004, *q]
        mujoco.mj_forward(self.model, self.data)

    def clear_of(self, arm, zone):
        if not super().clear_of(arm, zone):
            return False
        # Keep the overhead crossing locked while the tool or its payload
        # could still be traversing the shared approach cylinder.
        center = np.asarray(STATIONS[zone].xy)
        if np.linalg.norm(arm.tcp[:2] - center) < .11:
            return False
        ids = arm.collision_geoms
        pos = self.data.geom_xpos[ids]
        radii = self.model.geom_rbound[ids]
        inside = np.linalg.norm(pos[:, :2] - center, axis=1) < .073 + radii
        return not np.any(inside & (pos[:, 2] - radii < STATIONS[zone].z + .29))

    def collision(self, data=None):
        d = self.data if data is None else data
        contacts = d.contact
        if not len(contacts):
            return None
        first = self.robot_index[contacts.geom1]
        second = self.robot_index[contacts.geom2]
        if ((first * second != 0) & (first != second) & (contacts.dist <= 0)).any():
            return "arm_to_arm: unexpected inter-arm contact"
        if not (((first | second) != 0) & (contacts.dist < -.00005)).any():
            return None
        return super().collision(d)
