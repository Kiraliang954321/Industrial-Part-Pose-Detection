"""Read-only ground-truth sink. None of these measurements feed the controller."""

import math
from dataclasses import asdict

import numpy as np

from .recipes import (
    MAX_COUNT,
    RECIPES,
    SEGMENTS,
    SHAFT_HEIGHT,
    STATIONS,
    TRAY_HALF,
    output,
)


def tilt(axis):
    return math.degrees(math.acos(np.clip(axis[2], -1., 1.)))


class Evaluator:
    def __init__(self, cell, specs):
        self.cell = cell
        self.specs = dict(zip(cell.parts, specs, strict=True))
        self.initial = {}
        self.selected = {}
        self.actual = {}
        self.records = {}
        self.scans = []
        self.collisions = []

    def _near(self, point, bodies):
        if not bodies:
            return None
        errors = {body: np.linalg.norm(self.cell.data.xpos[body] - point) for body in bodies}
        body = min(errors, key=errors.get)
        return body if errors[body] < .008 else None

    def _axis(self, body):
        return self.cell.data.xmat[body].reshape(3, 3)[:, 2]

    def _scan(self, event):
        center = STATIONS["A"].xy
        present = {i for i in self.specs if np.all(
            np.abs(self.cell.data.xpos[i, :2] - center) < np.add(TRAY_HALF, .02))}
        matches = {}
        for detection in event["detections"]:
            body = self._near(detection["xyz"], present - matches.keys())
            if body is not None:
                matches[body] = detection
        rows = []
        for body in sorted(present):
            observed = matches.get(body, {})
            rows.append({"body": body, "expected": self.specs[body].recipe,
                         "predicted": observed.get("recipe"), "track": observed.get("track"),
                         "face": observed.get("face"), "expected_face": self.specs[body].face,
                         "reason": observed.get("reason"), "occluded": observed.get("occluded_views"),
                         "quality": observed.get("quality"), "visible": observed.get("visible")})
        self.scans.append({"frame": event["frame"], "zone": event["zone"], "items": rows,
                           "extra": len(event["detections"]) - len(matches)})

    def held_body(self, arm):
        channels = [set(), set()]
        for a, b in self.cell.data.contact.geom:
            for channel, pad in enumerate(arm.pads):
                other = b if pad == a else a if pad == b else None
                if other is not None and other in self.cell.part_geoms:
                    channels[channel].add(int(self.cell.model.geom_bodyid[other]))
        common = channels[0] & channels[1]
        return next(iter(common)) if len(common) == 1 else None

    def _pose(self, job, body, zone, pose):
        actual = self.cell.data.xpos[body]
        axis = self._axis(body)
        angle = tilt(axis)
        face = "front" if angle < 15 else "back" if angle > 165 else "side"
        delta = None
        if pose["axis"] is not None:
            cosine = np.dot(axis, pose["axis"])
            if pose["face"] == "side":
                cosine = abs(cosine)
            delta = math.degrees(math.acos(np.clip(cosine, -1., 1.)))
        error = {"zone": zone, "center_mm": float(1000 * np.linalg.norm(actual - pose["xyz"])),
                 "axis_deg": delta, "actual_tilt_deg": angle, "face_correct": face == pose["face"],
                 "recipe_correct": self.specs[body].recipe == pose["recipe"]}
        recipe = RECIPES.get(self.specs[body].recipe)
        teeth = recipe.teeth if recipe else 0
        if teeth and pose["tooth_phase_rad"] is not None:
            rotation = self.cell.data.xmat[body].reshape(3, 3)
            yaw = math.atan2(rotation[1, 0], rotation[0, 0])
            residual = math.remainder(yaw - pose["tooth_phase_rad"], math.tau / teeth)
            error["phase_error_deg"] = math.degrees(abs(residual))
            error["phase_to_target_deg"] = math.degrees(abs(math.remainder(yaw, math.tau / teeth)))
        if zone.endswith("_held"):
            arm = self.cell.arms["R3"]
            offset = arm.rotation.T @ (actual - arm.tcp)
            error["in_hand_mm"] = (offset * 1000).tolist()
            visual = arm.rotation.T @ (np.asarray(pose["xyz"]) - arm.tcp)
            error["observed_in_hand_mm"] = (visual * 1000).tolist()
            if zone != "B_held":
                base = next((p for p in self.records[job]["poses"]
                             if p["zone"] == "B_held"), None)
                if base is not None:
                    self.records[job]["slip_mm"] = float(np.linalg.norm(offset * 1000 - base["in_hand_mm"]))
                    self.records[job]["observed_slip_mm"] = float(np.linalg.norm(
                        visual * 1000 - base["observed_in_hand_mm"]))
        self.records[job].setdefault("poses", []).append(error)

    def _assembly(self, record, body, zone):
        cell = self.cell
        d = cell.data
        recipe = RECIPES.get(self.specs[body].recipe)
        if recipe is None:
            record.update(correct_fixture=False, assembled=False)
            return
        shaft_id = cell.model.geom(f"shaft_{zone}").id
        shaft = d.geom_xpos[shaft_id]
        position = d.xpos[body]
        radial = float(np.linalg.norm(position[:2] - shaft[:2]))
        engaged = float(shaft[2] + SHAFT_HEIGHT / 2 - (position[2] - recipe.height / 2))
        angle = tilt(self._axis(body))
        clearance = recipe.bore * math.cos(math.pi / SEGMENTS) - cell.model.geom_size[shaft_id, 0]
        support = cell.supported(zone, body)
        arm = cell.arms["R3"]
        released = not arm.gripping() and arm.aperture > .033 and self.held_body(arm) is None
        still = bool(np.linalg.norm(d.cvel[body]) < .025)
        record.update(fixture=zone, correct_fixture=recipe.fixture == zone,
                      radial_mm=1000 * radial, engaged_mm=1000 * engaged, tilt_deg=angle,
                      clearance_mm=float(1000 * clearance), supported=support,
                      released=released, still=still, assembled=bool(
                          zone == recipe.fixture and support and still and released and angle < 4
                          and radial < clearance and .005 < engaged < .007))

    def observe(self, event):
        kind, job = event["event"], event["job"]
        if kind == "collision":
            self.collisions.append(dict(event))
        if kind == "settled":
            self.initial = {
                i: {**asdict(spec), "xyz": self.cell.data.xpos[i].tolist(),
                    "axis": self._axis(i).tolist(), "tilt_deg": tilt(self._axis(i))}
                for i, spec in self.specs.items()
            }
        if kind == "frame" and event["zone"] in ("A", "A_after"):
            self._scan(event)
        if kind == "selected":
            body = self._near(event["estimate"]["xyz"], self.specs)
            self.selected[job] = body
            self.records[job] = {"target": body}
            if body is not None:
                self._pose(job, body, "A", event["estimate"])
        if kind == "state" and event["state"] == "FEED":
            actual = self.held_body(self.cell.arms["R1"])
            self.actual[job] = actual
            self.records[job].update(picked=actual, correct_pick=(
                actual is not None and actual == self.selected[job]
                and self.specs[actual].recipe == event["recipe"]))
        body = self.actual.get(job)
        if body is None:
            return
        record = self.records[job]
        if kind == "quarantined":
            xy = event["dest"]["xy"]
            record["isolated"] = bool(self.cell.supported("A", body) and np.linalg.norm(
                self.cell.data.xpos[body, :2] - xy) < .01 and np.linalg.norm(self.cell.data.cvel[body]) < .025)
        if kind == "observation":
            self._pose(job, body, event["zone"], event["estimate"])
            if event["zone"] == "B":
                pose = record["poses"][-1]
                recipe = RECIPES.get(self.specs[body].recipe)
                record["handoff_ok"] = bool(
                    recipe and pose["recipe_correct"] and pose["actual_tilt_deg"] < 4
                    and (not recipe.teeth or pose.get("phase_to_target_deg", math.inf) <= 3.))
        if kind == "permit":
            record.setdefault("permits", []).append({
                "zone": event["zone"], "sim_s": event["sim_s"],
                "correct": bool(record.get("correct_pick") and
                                (event["zone"] != "B" or record.get("handoff_ok")))})
        if kind in ("released", "assembly"):
            self._assembly(record, body, event["zone"])
            if kind == "released":
                record["fit_at_release"] = record["assembled"]
        if kind == "unloaded":
            dest = event["dest"]
            position = self.cell.data.xpos[body]
            recipe = RECIPES.get(self.specs[body].recipe)
            correct_tray = recipe and any(
                tuple(dest["xy"]) == output(recipe.family, i).xy for i in range(MAX_COUNT))
            record.update(output_xyz=position.tolist(), collected=bool(
                correct_tray and np.linalg.norm(position[:2] - dest["xy"]) < .010
                and abs(position[2] - dest["z"] - recipe.height / 2) < .001
                and np.linalg.norm(self.cell.data.cvel[body]) < .025
                and self.cell.supported("A", body) and not self.cell.supported(event["zone"])))

    def results(self, jobs):
        completed = set()
        rows = []
        for job in jobs:
            record = self.records.get(job.name, {})
            body = record.get("picked")
            passed = bool(job.state == "COMPLETE" and record.get("correct_pick")
                          and record.get("handoff_ok") and record.get("fit_at_release")
                          and record.get("assembled")
                          and record.get("collected") and body not in completed)
            if passed:
                completed.add(body)
            rows.append({"job": job.name, "state": job.state, "owner": job.owner, "reason": job.reason,
                         "last_owner": job.last_owner, "previous_state": job.last_state,
                         "token": job.token, "recipe": job.recipe.name if job.recipe else None,
                         "start_s": job.started, "end_s": job.ended, "physical_success": passed,
                         "physical": record})
        stock = []
        for i, spec in self.specs.items():
            job = next((name for name, body in self.actual.items() if body == i), None)
            stock.append({"body": i, "initial": self.initial.get(i, asdict(spec)), "job": job,
                          "final_xyz": self.cell.data.xpos[i].tolist(), "physical_success": i in completed})
        return {"jobs": rows, "stock": stock, "scans": self.scans, "collisions": self.collisions}
