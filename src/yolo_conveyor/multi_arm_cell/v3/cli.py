"""MAC-V3 three-arm simulation, with independent post-step evidence."""

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from yolo_conveyor.orientation.common import sha256

from ..recording import write_json
from ..v2.evaluation import Evaluator, tilt
from ..v2.faults import Disturbance, FaultVision
from ..v2.pipeline import Pipeline
from ..v2.recipes import MAX_COUNT, RECIPES
from ..v2.recording import Journal, configuration, fingerprint
from ..v2.timeline import timeline
from .advanced_pose import AdvancedPipelineMixin, AdvancedVision
from .assembly import AssemblyEvaluatorMixin, AssemblyMixin
from .datum import DatumMixin, illuminated
from .joining import JoinMixin, JoinScore
from .pose import PosePipelineMixin, PoseVision
from .scene import Cell, stock
from .schedule import ScheduleMixin
from .viewer import attach_stills, display


class Workcell(DatumMixin, ScheduleMixin, AdvancedPipelineMixin, PosePipelineMixin, JoinMixin,
               AssemblyMixin, Pipeline):
    """The shared controller never receives the stock manifest or evaluator."""


class Score(JoinScore, AssemblyEvaluatorMixin, Evaluator):
    """Independent geometry and contact scoring."""

    def observe(self, event):
        super().observe(event)
        if event["event"] == "datum":
            job = event["job"]
            body = (self._near(event["xyz"], self.specs) if event["zone"] == "A"
                    else self.actual.get(job))
            if body is not None:
                r = self.cell.data.xmat[body].reshape(3, 3)
                delta = r.T @ np.array(event["rotation"])
                angle = np.degrees(np.arccos(np.clip((np.trace(delta)-1)/2, -1., 1.)))
                error = np.linalg.norm(self.cell.data.xpos[body] - event["xyz"])
                self.datum_scores.append({"job": job, "body": body, "zone": event["zone"],
                                          "yaw_deg": float(np.degrees(np.arctan2(r[1, 0], r[0, 0]))),
                                          "rotation_deg": float(angle), "center_mm": float(error*1000)})

    def results(self, jobs):
        result = super().results(jobs)
        if self.cell.datum:
            result["datum"] = self.datum_scores
            for row in result["jobs"]:
                measurements = [d for d in self.datum_scores if d["job"] == row["job"]]
                row["physical"]["datum"] = measurements
                if row["physical_success"]:
                    body = row["physical"]["picked"]
                    row["physical_success"] = all(
                        any(d["body"] == body and d["zone"] == zone and d["rotation_deg"] < 5
                            and d["center_mm"] < 1 and abs(d["yaw_deg"]) <= 5 for d in measurements)
                        for zone in ("B", row["physical"]["fixture"]))
                    if self.specs[body].face.startswith("cradle/"):
                        row["physical_success"] &= any(
                            d["body"] == body and d["zone"] == "A" and d["rotation_deg"] < 5
                            and d["center_mm"] < 1 for d in measurements)
            passed = {j["job"] for j in result["jobs"] if j["physical_success"]}
            for item in result["stock"]:
                item["physical_success"] = item["job"] in passed
        return result

    def _pose(self, job, body, zone, pose):
        super()._pose(job, body, zone, pose)
        if pose["axis"] is not None:
            error = self.records[job]["poses"][-1]
            error["observed_tilt_deg"] = tilt(pose["axis"])
            error["tilt_error_deg"] = abs(abs(error["actual_tilt_deg"] - 90.)
                                          - abs(error["observed_tilt_deg"] - 90.))


class OpticalJournal(Journal):
    def event(self, row):
        if row["event"] in ("datum", "datum_unavailable"):
            row["images"] = []
            for name, image in self.flow.datum_images.items():
                filename = f"rgb/code-{self.flow.inspection.frame:05d}-{name}.png"
                if not cv2.imwrite(str(self.path / filename), image):
                    raise OSError(filename)
                row["images"].append(filename)
        super().event(row)


class InjectedVision(FaultVision, PoseVision):
    """Apply the V2 camera fault boundary to the V3 estimator."""


def sources():
    folder = Path(__file__).resolve().parent
    paths = [*folder.glob("*.py"), *(folder.parents[3] / "scripts").glob("*_multi_arm_cell_v3.py")]
    return {**fingerprint(), **{p.relative_to(folder.parents[3]).as_posix(): sha256(p)
                                for p in sorted(paths)}}


def destination(name):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return Path("runs/multi-arm-cell-v3") / f"{name}-{stamp}"


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=Path("data/robot-assets/panda-a662de6"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=9301)
    parser.add_argument("--count", type=int, default=4, choices=range(1, MAX_COUNT + 1))
    parser.add_argument("--scenario", choices=("mixed", "single", "complex", "incline", "stack"), default="complex")
    parser.add_argument("--angle-deg", type=float, default=34.7)
    parser.add_argument("--datum", action="store_true")
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--process", choices=("standard", "mesh", "force", "precision", "press", "thread"),
                        default="standard")
    parser.add_argument("--clearance-um", type=float, default=25.)
    parser.add_argument("--recipe", choices=tuple(RECIPES), default="gear")
    parser.add_argument("--face", choices=("front", "back", "side", "tilt6", "tilt10"), default="front")
    parser.add_argument("--fault", choices=("black-A", "black-I", "black-B", "occluded",
                                          "wrong-recipe", "empty", "drop", "slip", "wrong-phase",
                                          "missing-code"))
    parser.add_argument("--shaft-offset-mm", type=float, default=0.)
    parser.add_argument("--reject-recipe", choices=tuple(RECIPES))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headless", action="store_true")
    mode.add_argument("--viewer", action="store_true")
    parser.add_argument("--speed", type=float, default=1.)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--stills", action="store_true")
    parser.add_argument("--video-speed", type=float, default=4.)
    schedule = parser.add_mutually_exclusive_group()
    schedule.add_argument("--serial", action="store_false", dest="parallel")
    schedule.add_argument("--parallel", action="store_true", dest="parallel")
    parser.set_defaults(parallel=True)
    args = parser.parse_args(argv)
    args.headless = not args.viewer
    if args.scenario == "incline":
        args.count = 1
        if not 0 <= args.angle_deg <= (180 if args.datum else 90) or args.recipe == "bearing":
            parser.error("incline requires a gear and 0..90 degrees (0..180 with --datum)")
    if args.scenario == "stack" and (args.datum or not 2 <= args.count <= 6):
        parser.error("stack requires 2..6 unmarked parts")
    if args.fault == "missing-code" and not args.datum:
        parser.error("missing-code requires --datum")
    if args.scenario in ("incline", "stack") and args.fault:
        parser.error("camera fault injection uses standard supply")
    if args.process == "mesh" and args.recipe == "bearing":
        parser.error("mesh requires gear or gear_l")
    if not 10 <= args.clearance_um <= 40:
        parser.error("precision radial gap must be in [10, 40] micrometres")
    if args.process in ("force", "precision", "press", "thread") and args.recipe != "bearing":
        parser.error("this cartridge fixture requires bearing")
    if args.process != "standard" and args.scenario != "single":
        parser.error("dedicated assembly fixtures use --scenario single")
    if args.scenario == "single":
        args.count = 1
        if args.face.startswith("tilt") and args.recipe == "bearing":
            parser.error("the inclined support is for gears only")
    if args.fault == "wrong-phase" and not any(s.recipe.startswith("gear") for s in stock(args)):
        parser.error("wrong-phase requires a gear")
    if not .125 <= args.speed <= 16 or not .25 <= args.video_speed <= 16:
        parser.error("viewer or recording speed out of range")
    if not -12 <= args.shaft_offset_mm <= 12 or args.seed < 0:
        parser.error("shaft offset must be in [-12, 12] mm and seed non-negative")
    args.output = args.output or destination(f"{args.scenario}-{args.seed}")
    return args


def episode(args):
    specs = stock(args)
    with Cell(args.assets, specs, args.seed, wrong_phase=args.fault == "wrong-phase",
              shaft_offset=args.shaft_offset_mm / 1000, process=args.process,
              datum=args.datum, baseline=args.baseline, clearance_um=args.clearance_um) as cell:
        args.output.mkdir(parents=True, exist_ok=False)
        flags = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
        config = configuration(cell, flags)
        config.update(source_sha256=sources(), version="MAC-V3")
        write_json(args.output / "config.json", config)
        with display(cell, args) as screen:
            capture = screen.native.capture if screen else cell.capture
            vision = (InjectedVision(capture, cell.calibration, args.fault) if args.fault
                      else PoseVision(capture, cell.calibration))
            if args.scenario in ("incline", "stack"):
                vision = AdvancedVision(capture, cell.calibration, args.scenario)
            journal = OpticalJournal(args.output, cell, specs, vision)
            journal.evaluation = Score(cell, specs)
            journal.evaluation.datum_scores = []
            with journal:
                flow = Workcell(cell, vision, args.count, journal.event,
                                reject_recipe=args.reject_recipe, parallel=args.parallel)
                if args.datum:
                    journal.flow = flow
                    flow.datums = {}
                    def coded_frame(name):
                        if args.fault == "missing-code" and (name == "B" or name.startswith("uv_B_")):
                            return capture(name)
                        return illuminated(cell, screen, name)
                    flow.datum_capture = coded_frame
                    if args.scenario == "incline":
                        vision.datum_capture = flow.datum_capture
                if screen:
                    screen.attach(flow, journal)
                    if args.stills:
                        attach_stills(screen, flow, args.output)
                else:
                    flow.clock.tick = lambda segments: journal.activity.sample(flow, segments)
                if args.fault in ("empty", "drop", "slip"):
                    flow.clock.disturbance = Disturbance(args.fault, cell, flow.emit)
                try:
                    flow.run()
                except (Exception, KeyboardInterrupt) as exc:
                    if not flow.hold:
                        flow.stop(RuntimeError(f"{type(exc).__name__}: {exc}"))
                    journal.finish(flow, time.perf_counter() - flow.started)
                    raise
                result = journal.finish(flow, time.perf_counter() - flow.started)
            if args.count > 1:
                timeline(args.output)
            return result, screen.finish() if screen else None


def main(argv=None):
    args = options(argv)
    base = args.output
    restart = 0
    while True:
        result, seed = episode(args)
        print(args.output.resolve(), result["outcomes"], result["hold"] or "")
        print(f"{result['validated']}/{result['planned']} validated, "
              f"{result['sim_s']:.3f} sim s, {result['validated_per_sim_min']:.3f} parts/min, "
              f"triple {result['activity']['three_effective_fraction']:.2%}")
        if seed is None:
            return 0 if result["validated"] == result["planned"] else 2
        restart += 1
        args.seed = seed
        args.output = base / f"restart-{restart:03d}"
