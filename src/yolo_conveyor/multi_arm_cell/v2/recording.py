"""Per-episode event, raw optical and reproducibility records."""

import hashlib
import json
import platform
from pathlib import Path

import cv2
import mujoco
import numpy as np

from yolo_conveyor.orientation.common import sha256
from yolo_conveyor.simulation.robot_assets import PANDA_COMMIT

from ..recording import _range, _wilson, write_json
from .activity import Activity
from .evaluation import Evaluator
from .recipes import RECIPES


def fingerprint():
    directory = Path(__file__).resolve().parent
    package = directory.parents[1]
    files = [*directory.glob("*.py"), *directory.parent.glob("*.py")]
    files += [package / f"{name}.py" for name in (
        "annular/assets", "held/geometry", "orientation/common", "simulation/grasp_geometry",
        "simulation/panda_scene", "simulation/panda_control", "simulation/robot_assets")]
    return {path.relative_to(package).as_posix(): sha256(path) for path in sorted(files)}


def configuration(cell, options):
    cameras = {}
    for i in range(cell.model.ncam):
        name = cell.model.camera(i).name
        cameras[name] = {k: v.tolist() for k, v in cell.calibration(name).items()}
    return {
        **options, "mode": "vision", "assisted_grasp": False, "real_device_gate": "CLOSED",
        "recipes": [recipe.revision for recipe in RECIPES.values()],
        "dt": cell.model.opt.timestep, "calibration_id": "mac-v2-rgb-1", "cameras": cameras,
        "python": platform.python_version(), "platform": platform.platform(),
        "mujoco": mujoco.__version__, "numpy": np.__version__, "opencv": cv2.__version__,
        "robot_commit": PANDA_COMMIT, "assets_sha256": sha256(cell.asset_root / "asset-manifest.json"),
        "xml_sha256": hashlib.sha256(cell.xml.encode()).hexdigest(),
        "source_sha256": fingerprint(),
    }


class Journal:
    def __init__(self, path, cell, specs, vision):
        self.path = path
        self.cell = cell
        self.evaluation = Evaluator(cell, specs)
        self.vision = vision

    def __enter__(self):
        (self.path / "rgb").mkdir()
        self.events = (self.path / "events.jsonl").open("x", encoding="utf-8", newline="\n")
        self.activity = Activity(self.path, self.evaluation)
        return self

    def __exit__(self, *_):
        self.events.close()
        self.activity.close()

    def event(self, row):
        if row["event"] in ("frame", "uncertain"):
            files = []
            for name, image in self.vision.views.items():
                file = f"rgb/{row['frame']:05d}-{name}.png"
                if not cv2.imwrite(str(self.path / file), image):
                    raise OSError(f"could not save {file}")
                files.append(file)
            row["images"] = files
        if row["event"] == "hold":
            spec = mujoco.mjtState.mjSTATE_INTEGRATION
            state = np.empty(mujoco.mj_stateSize(self.cell.model, spec))
            mujoco.mj_getState(self.cell.model, self.cell.data, state, spec)
            np.save(self.path / "hold_state.npy", state)
        self.events.write(json.dumps(row, allow_nan=False) + "\n")
        self.events.flush()
        self.evaluation.observe(row)

    def finish(self, pipeline, elapsed):
        facts = self.evaluation.results(pipeline.jobs)
        write_json(self.path / "evaluator.json", facts)
        jobs = facts["jobs"]
        count = sum(j["physical_success"] for j in jobs)
        poses = [p for job in jobs for p in job["physical"].get("poses", [])]
        summary = {
            "planned": len(jobs), "validated": count, "wilson95": _wilson(count, len(jobs)),
            "outcomes": [j["state"] for j in jobs], "hold": pipeline.hold,
            "wrong_accepts": sum(j["state"] == "COMPLETE" and not j["physical_success"] for j in jobs),
            "collisions": len(facts["collisions"]),
            "wrong_permits": sum(not p["correct"] for j in jobs for p in j["physical"].get("permits", [])),
            "failed_fits_at_release": sum(j["physical"].get("fit_at_release") is False for j in jobs),
            "sim_s": pipeline.now, "wall_s": elapsed,
            "cycle_s": _range([j["end_s"] - j["start_s"] for j in jobs if j["physical_success"]]),
            "activity": self.activity.summary(pipeline.now),
            "validated_per_sim_min": 60 * count / pipeline.now if pipeline.now else 0.,
            "center_mm": _range([p["center_mm"] for p in poses]),
            "axis_deg": _range([p["axis_deg"] for p in poses if p["axis_deg"] is not None]),
            "radial_mm": _range([j["physical"]["radial_mm"] for j in jobs if "radial_mm" in j["physical"]]),
        }
        write_json(self.path / "summary.json", summary)
        return summary
