"""Public geometry for the calibrated cameras, grippers and three round arbors.

All lengths in metres. A profile band is (lower z, upper z, lower radius,
upper radius, mass fraction) in the part frame. +Z is the process face.
"""

from dataclasses import dataclass

from ..config import STATIONS as V1_STATIONS
from ..config import TABLE_Z, Station


@dataclass(frozen=True)
class Recipe:
    name: str
    family: str
    fixture: str
    bore: float
    shaft: float
    height: float
    mass: float
    bands: tuple[tuple[float, float, float, float, float], ...]
    teeth: int = 0

    @property
    def radius(self):
        return max(max(b[2:4]) for b in self.bands)

    @property
    def revision(self):
        return f"{self.name}/1"

    @property
    def opening(self):
        # Each jaw encoder reads half the opening, including a 4 mm pad.
        return self.radius + .011

    @property
    def clamp(self):
        return self.radius - .003


BEARING = Recipe(
    "bearing", "flanged_bearing", "D1", .0045, .0028, .012, .017,
    ((-.006, .003, .0113, .0113, .70), (.003, .006, .013, .013, .30)),
)
GEAR = Recipe(
    "gear", "bevel_gear", "D2", .005, .0034, .016, .023,
    ((-.008, -.0023, .0083, .0083, .18), (-.0023, .0043, .015, .015, .54),
     (.0043, .008, .0135, .010, .28)), 18,
)
GEAR_L = Recipe(
    "gear_l", "bevel_gear", "D3", .006, .0042, .018, .030,
    ((-.009, -.0028, .0097, .0097, .18), (-.0028, .0048, .018, .018, .54),
     (.0048, .009, .0165, .012, .28)), 22,
)
RECIPES = {item.name: item for item in (BEARING, GEAR, GEAR_L)}
SHAFT_HEIGHT = .0065
SEGMENTS = 24
STATIONS = {
    "A": Station((-.96, -.005), TABLE_Z),
    "I": V1_STATIONS["I"],
    "C": Station((-.09, .135), .90),
    "B": V1_STATIONS["B"],
    "D1": Station((.885, .028), .90),
    "D2": Station((.995, .028), .90),
    "D3": Station((1.105, .028), .90),
}
TRAY_HALF = (.112, .084)
CAMERA_SIZE = 640
TRAVEL_Z = 1.075
HOLD_HEIGHT = .023
MAX_COUNT = 8


def output(family, index):
    """Two physically separate two-row finished-goods trays."""
    if not 0 <= index < MAX_COUNT:
        raise ValueError("output tray full")
    x = (.65 if family == "flanged_bearing" else .90) + (index % 4) * .061
    return Station((x, .135 + (index // 4) * .060), TABLE_Z)


def quarantine(arm, index):
    if not 0 <= index < MAX_COUNT:
        raise ValueError("quarantine tray full")
    x = (.103 if arm == "R2" else .792) + (index % 4) * .058
    return Station((x, -.105 + .06 * (index // 4)), TABLE_Z)
