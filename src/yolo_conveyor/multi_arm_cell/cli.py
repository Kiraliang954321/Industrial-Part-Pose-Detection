"""Reproducible MAC-V1 serial/overlapping simulation, native GUI and evidence."""

import argparse
import platform
import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

import cv2
import mujoco
import numpy as np

from yolo_conveyor.orientation.common import sha256
from yolo_conveyor.simulation.robot_assets import PANDA_COMMIT

from .coordinator import Coordinator
from .perception import Vision
from .recording import Recorder, finish_run, write_json
from .scene import Cell


def _options(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=Path("data/robot-assets/panda-a662de6"))
    parser.add_argument("--mode", choices=("vision", "reference"), default="vision")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--faces", default="front", help="Comma-separated supply order, max 3")
    parser.add_argument("--output", type=Path)
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--viewer", action="store_true")
    display.add_argument("--headless", action="store_true")
    parser.add_argument("--record", action="store_true", help="Save uncut physics/RGB video")
    parser.add_argument("--speed", type=float, default=2., help="Initial viewer speed")
    parser.add_argument("--video-speed", type=float, default=3., help="Uncut recording playback multiplier")
    parser.add_argument("--serial", action="store_true", help="Disable R1 approach during R3 application")
    parser.add_argument("--blank", choices=("I", "B"), help="Test a black fixed-camera frame at a buffer")
    parser.add_argument("--shaft-offset-mm", type=float, default=0., help="Fixture fault injection")
    args = parser.parse_args(argv)
    args.faces = tuple(face.strip() for face in args.faces.split(","))
    if not 1 <= len(args.faces) <= 3 or set(args.faces) - {"front", "back", "side"}:
        parser.error("--faces must list one to three front/back/side workpieces")
    if args.episodes < 1 or args.seed < 0:
        parser.error("--episodes must be positive and --seed non-negative")
    if not .25 <= args.speed <= 8 or not .5 <= args.video_speed <= 12:
        parser.error("supported --speed is .25–8 and --video-speed is .5–12")
    if not -12 <= args.shaft_offset_mm <= 12:
        parser.error("--shaft-offset-mm must be in [-12, 12]")
    if args.blank and args.mode != "vision":
        parser.error("--blank requires image-driven vision mode")
    if args.output is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        args.output = Path("runs/multi-arm-cell") / f"{args.mode}-{args.seed}-{stamp}"
    return args


def _config(args, cell):
    calibrations = {}
    for i in range(cell.model.ncam):
        name = cell.model.camera(i).name
        calibrations[name] = {k: v.tolist() for k, v in cell.calibration(name).items()}
    return {
        "mode": args.mode, "start_seed": args.seed, "requested_episodes": args.episodes,
        "faces": args.faces, "shaft_offset_mm": args.shaft_offset_mm, "blank_view": args.blank,
        "overlap": not args.serial, "video_playback": args.video_speed if args.record else None,
        "physics_step_s": cell.model.opt.timestep, "resolution_px": [cell.size, cell.size],
        "packages": {"platform": platform.platform(), "python": platform.python_version(),
                     "mujoco": mujoco.__version__, "opencv": cv2.__version__, "numpy": np.__version__},
        "robot_asset_commit": PANDA_COMMIT,
        "robot_manifest_sha256": sha256(cell.asset_root / "asset-manifest.json"),
        "source_sha256": {path.name: sha256(path) for path in sorted(Path(__file__).parent.glob("*.py"))},
        "calibration_version": "mac-v1-dev-1", "calibrations": calibrations,
        "real_device_gate": "CLOSED",
    }


def main(argv=None):
    args = _options(argv)
    if args.mode == "reference":
        from .reference import Reference
    if args.viewer:
        from .viewer import Interactive
    try:
        with Cell(args.assets, args.faces, shaft_offset=args.shaft_offset_mm / 1000.) as cell:
            args.output.mkdir(exist_ok=False, parents=True)
            write_json(args.output / "config.json", _config(args, cell))
            episodes = []
            seed = args.seed
            completed = 0
            with (Interactive(cell, args.speed) if args.viewer else nullcontext()) as display:
                while completed < args.episodes:
                    cell.reset(seed)
                    if display is not None:
                        display.new_episode(seed)

                    def capture(name):
                        image = cell.capture(name)
                        return np.zeros_like(image) if name == args.blank else image

                    source = (Reference(cell) if args.mode == "reference" else Vision(capture, cell.calibration))
                    folder = args.output / f"episode-{len(episodes) + 1:03d}"
                    with Recorder(folder, cell, source,
                                  video_speed=args.video_speed if args.record else None) as recorder:
                        def step(flow, arm, stage):
                            if display is not None:
                                display.tick(flow, recorder)
                            recorder.tick(flow, arm, stage)

                        flow = Coordinator(cell, source, sink=recorder.event, tick=step,
                                           overlap=not args.serial)
                        jobs = flow.run()
                        episodes.append({
                            "seed": seed, "path": folder.name, "sim_time_s": flow.now,
                            "jobs": jobs, "events": flow.events, "video_frames": recorder.frames,
                        })
                        summary = finish_run(args.output, args.mode, episodes)
                        print(f"{args.mode} seed={seed} "
                              f"{', '.join(job['outcome'] for job in jobs)} "
                              f"({flow.now:.2f} sim s)", flush=True)
                        action = display.result(flow, recorder, jobs) if display is not None else "NEXT"
                    if action == "CLOSE":
                        break
                    if action == "NEXT":
                        completed += 1
                        seed += 1
            print(f'Physical completion {summary["physical_success"]}/{summary["scheduled_jobs"]}')
            print(args.output.resolve())
            return 0 if completed == args.episodes and summary["physical_success"] == summary["scheduled_jobs"] else 2
    except (OSError, ValueError, RuntimeError, mujoco.FatalError) as exc:
        print(f"MAC-V1: {exc}", file=sys.stderr)
        return 2
