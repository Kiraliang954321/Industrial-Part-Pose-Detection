"""Explicit mechanical-reference adapter. Never constructed by vision mode."""


from .observation import Pose, Uncertain


class Reference:
    mode = "reference"

    def __init__(self, cell):
        self.cell = cell

    def sample(self, index, zone, expected=None):
        del zone, expected
        d = self.cell.data
        part = self.cell.parts[index]
        center = d.xpos[part]
        axis = d.xmat[part].reshape(3, 3)[:, 2]
        if abs(axis[2]) < .94:
            raise Uncertain("reference_part_outside_flat_envelope")
        return Pose(tuple(center), "front" if axis[2] > 0 else "back", 1., axis=tuple(axis))
