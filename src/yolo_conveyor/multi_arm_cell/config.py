"""MAC-V1 development geometry and tolerances in SI units."""

from dataclasses import dataclass

TABLE_Z = 0.80
BASE_X = {"R1": -0.66, "R2": 0.0, "R3": 0.66}
BASE_Y = -0.40
HEIGHT = 0.007
BORE_RADIUS = 0.004
FLANGE_RADIUS = 0.0125
RIM_RADIUS = 0.011
FLANGE_WIDTH = 0.0015
SHAFT_RADIUS = 0.0026
SHAFT_HEIGHT = 0.0045
OPEN = 0.04
CLOSE = 0.005
MAJOR_VIEW_SIZE = 480


@dataclass(frozen=True)
class Station:
    xy: tuple[float, float]
    z: float


STATIONS = {
    "A": Station((-1.00, 0.02), TABLE_Z),
    "I": Station((-0.33, 0.04), 0.90),
    "C": Station((0.00, 0.09), 0.90),
    "B": Station((0.33, 0.04), 0.90),
    "D": Station((0.99, 0.04), 0.90),
}

# Independent nests in the loading tray and the completed-part shelf.
LOAD_OFFSETS = ((0.0, 0.0), (-0.055, 0.035), (0.052, 0.055))
OUTPUTS = (
    Station((0.93, 0.15), TABLE_Z),
    Station((1.00, 0.15), TABLE_Z),
    Station((1.07, 0.15), TABLE_Z),
)
