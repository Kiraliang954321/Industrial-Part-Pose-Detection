"""Independent physical checks. Their outputs never authorize a robot action."""

import math

import numpy as np

from .config import BORE_RADIUS, HEIGHT, OUTPUTS, SHAFT_HEIGHT, SHAFT_RADIUS


class Evaluator:
    def __init__(self, cell):
        self.cell = cell
        self.records = [{} for _ in cell.parts]

    def observe(self, event):
        phase = event["event"]
        if phase not in ("observation", "assembly", "collected"):
            return
        index = event["index"]
        body = self.cell.parts[index]
        d, m = self.cell.data, self.cell.model
        record = self.records[index]
        position = d.xpos[body].copy()
        axis = d.xmat[body].reshape(3, 3)[:, 2]
        if phase == "observation":
            predicted = np.asarray(event["estimate"]["xyz"])
            record.setdefault("pose_errors", []).append({
                "zone": event["zone"], "center_error_mm": float(1000 * np.linalg.norm(predicted - position)),
                "face_correct": (None if event["estimate"]["face"] == "unknown" else
                                 bool((event["estimate"]["face"] == "front") == (axis[2] > 0))),
                "axis_error_deg": (
                    float(np.degrees(np.arccos(np.clip(np.dot(event["estimate"]["axis"], axis), -1, 1))))
                    if event["estimate"]["axis"] is not None else None
                ),
            })
        elif phase == "assembly":
            shaft = d.geom_xpos[m.geom("shaft").id]
            radial = float(np.linalg.norm(position[:2] - shaft[:2]))
            engagement = float(shaft[2] + SHAFT_HEIGHT / 2 - (position[2] - HEIGHT / 2))
            angle = float(np.degrees(np.arccos(np.clip(axis[2], -1, 1))))
            contact = self.cell.supported("D", body)
            released = not self.cell.arms["R3"].gripping() and self.cell.arms["R3"].aperture > .033
            still = np.linalg.norm(d.cvel[body]) < .025
            record.update(
                radial_error_mm=1000 * radial, engaged_mm=1000 * engagement, axis_error_deg=angle,
                released=released, support_contact=contact,
                assembled=bool(released and still and contact and angle < 4
                               and radial < BORE_RADIUS * math.cos(math.pi / 24) - SHAFT_RADIUS
                               and .0028 < engagement < .0052),
            )
        elif phase == "collected":
            output = OUTPUTS[index]
            record["collected"] = bool(
                np.linalg.norm(position[:2] - output.xy) < .010
                and abs(position[2] - output.z - HEIGHT / 2) < .001
                and np.linalg.norm(d.cvel[body]) < .025
                and not self.cell.supported("D")
            )
