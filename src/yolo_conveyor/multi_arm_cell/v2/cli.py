"""Run MAC-V2 on a single MuJoCo clock using calibrated fixed RGB cameras."""

import argparse
import time
from datetime import datetime, timezone
from pathlib import Path

from ..recording import write_json
from .faults import Disturbance, FaultVision
from .perception import Vision
from .pipeline import Pipeline
from .recipes import MAX_COUNT, RECIPES
from .recording import Journal, configuration
from .scene import Cell, Spec, batch
from .timeline import timeline
from .viewer import display


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=Path("data/robot-assets/panda-a662de6"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=8, choices=range(1, MAX_COUNT + 1))
    parser.add_argument("--scenario", choices=("mixed", "single", "side", "complex"), default="mixed")
    parser.add_argument("--recipe", choices=tuple(RECIPES), default="bearing")
    parser.add_argument("--face", choices=("front", "back", "side"), default="front")
    parser.add_argument("--reject-recipe", choices=tuple(RECIPES))
    parser.add_argument("--fault", choices=("black-A", "black-I", "black-B", "occluded",
                                            "wrong-recipe", "empty", "drop", "slip"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headless", action="store_true", help="run without a visible window (default)")
    mode.add_argument("--viewer", action="store_true", help="native 3D dashboard, Space to start")
    parser.add_argument("--speed", type=float, default=1., help="viewer speed limit, 0.125 to 16")
    parser.add_argument("--record", action="store_true", help="save full workcell.mp4 and stills")
    parser.add_argument("--video-speed", type=float, default=4., help="fixed recording speed, 0.25 to 16")
    scheduling = parser.add_mutually_exclusive_group()
    scheduling.add_argument("--serial", action="store_false", dest="parallel")
    scheduling.add_argument("--parallel", action="store_true", dest="parallel")
    parser.set_defaults(parallel=True)
    parser.add_argument("--shaft-offset-mm", type=float, default=0.)
    args = parser.parse_args(argv)
    args.headless = not args.viewer
    if not .125 <= args.speed <= 16 or not .25 <= args.video_speed <= 16:
        parser.error("viewer or recording speed out of range")
    if not -12 <= args.shaft_offset_mm <= 12 or args.seed < 0:
        parser.error("shaft offset must be in [-12, 12] mm and seed non-negative")
    if args.scenario == "single":
        args.count = 1
        if args.face == "side" and args.recipe != "bearing":
            parser.error("edge recovery supports the flanged bearing")
    if args.output is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        args.output = Path("runs/multi-arm-cell-v2") / f"{args.scenario}-{args.seed}-{stamp}"
    return args


def episode(args):
    specs = (Spec(args.recipe, args.face),) if args.scenario == "single" else batch(
        args.count, args.scenario, args.seed)
    with Cell(args.assets, specs, args.seed, shaft_offset=args.shaft_offset_mm / 1000) as cell:
        args.output.mkdir(parents=True, exist_ok=False)
        flags = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
        write_json(args.output / "config.json", configuration(cell, flags))
        with display(cell, args) as screen:
            capture = screen.native.capture if screen else cell.capture
            vision = (FaultVision(capture, cell.calibration, args.fault) if args.fault
                      else Vision(capture, cell.calibration))
            with Journal(args.output, cell, specs, vision) as journal:
                pipeline = Pipeline(cell, vision, args.count, journal.event,
                                    reject_recipe=args.reject_recipe, parallel=args.parallel)
                if screen:
                    screen.attach(pipeline, journal)
                else:
                    pipeline.clock.tick = lambda segments: journal.activity.sample(pipeline, segments)
                if args.fault in ("empty", "drop", "slip"):
                    pipeline.clock.disturbance = Disturbance(args.fault, cell, pipeline.emit)
                try:
                    pipeline.run()
                except (Exception, KeyboardInterrupt) as exc:
                    # Preserve unexpected software failures as well as domain
                    # faults. Propagate the error after recording the stop.
                    if not pipeline.hold:
                        pipeline.stop(RuntimeError(f"{type(exc).__name__}: {exc}"))
                    journal.finish(pipeline, time.perf_counter() - pipeline.started)
                    raise
                result = journal.finish(pipeline, time.perf_counter() - pipeline.started)
            if args.count > 1 or args.record:
                timeline(args.output)
            return result, screen.finish() if screen else None


def main(argv=None):
    args = options(argv)
    base = args.output
    restart = 0
    while True:
        result, seed = episode(args)
        if seed is None:
            break
        restart += 1
        args.seed = seed
        args.output = base / f"restart-{restart:03d}"
    print(args.output.resolve())
    print(f"Seed {args.seed}: {result['validated']}/{result['planned']} physically verified, "
          f"{result['sim_s']:.2f} sim s, {result['wall_s']:.2f} wall s, "
          f"three-arm overlap {result['activity']['longest_triple_s']:.2f} s, {result['outcomes']}")
    if result["hold"]:
        print(result["hold"])
    return 0 if result["validated"] == result["planned"] else 2
