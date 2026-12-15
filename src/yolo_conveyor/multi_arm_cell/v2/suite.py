"""Pre-register and replay a bounded MAC-V2 development validation set."""

import argparse
import gc
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from yolo_conveyor.orientation.common import sha256

from ..recording import write_json
from .cli import episode, options
from .recording import fingerprint


def trials():
    cases = []

    def add(group, seed, *flags):
        name = f"{group}-{seed}"
        cases.append({"name": name, "group": group, "seed": seed,
                      "args": ["--headless", "--seed", str(seed), *flags]})

    # Three paired, never reset, eight-job worlds. Reverse the pair order on
    # alternate seeds. Only the extra, untimed repeat includes the movie.
    for seed in (8301, 8302, 8303):
        order = ("parallel", "serial") if seed % 2 else ("serial", "parallel")
        for policy in order:
            add(policy, seed, "--scenario", "complex", "--count", "8", f"--{policy}")
    for i in range(24):
        recipe = ("bearing", "gear", "bearing", "gear_l")[i % 4]
        face = ("front", "back")[(i // 4) % 2]
        add("normal", 8101 + i, "--scenario", "single", "--recipe", recipe, "--face", face)
    for seed in range(8201, 8209):
        add("edge", seed, "--scenario", "single", "--recipe", "bearing", "--face", "side")
    for i, recipe in enumerate(("bearing", "gear", "gear_l")):
        single = ("--scenario", "single", "--recipe", recipe, "--face", "front")
        for k, fault in enumerate(("black-A", "black-I", "black-B", "drop", "empty", "wrong-recipe")):
            add(fault, 8401 + 10 * k + i, "--scenario", "mixed", "--count", "3", "--fault", fault)
        for k, fault in enumerate(("occluded", "slip")):
            add(fault, 8461 + 10 * k + i, *single, "--fault", fault)
        add("blocked", 8481 + i, *single, "--shaft-offset-mm", "7")
        add("isolate", 8491 + i, "--scenario", "mixed", "--count", "4", "--reject-recipe", recipe)
    add("movie", 8301, "--scenario", "complex", "--count", "8", "--parallel",
        "--record", "--video-speed", "4")
    return cases


def sources():
    paths = fingerprint()
    scripts = Path(__file__).resolve().parents[4] / "scripts"
    for name in ("run_multi_arm_cell_v2.py", "validate_multi_arm_cell_v2.py"):
        paths[f"scripts/{name}"] = sha256(scripts / name)
    return paths


def freeze(root, assets):
    root.mkdir(parents=True, exist_ok=False)
    write_json(root / "plan.json", {
        "design": "MAC-V2 development validation v1", "frozen_utc": datetime.now(timezone.utc).isoformat(),
        "reference": "720d898e40334442cfb54ceb19765bd8e45f754f",
        "source_sha256": sources(), "assets_sha256": sha256(assets / "asset-manifest.json"),
        "trials": trials(),
    })


def verify_plan(root, assets):
    plan = json.loads((root / "plan.json").read_text(encoding="utf-8"))
    if plan["trials"] != trials() or plan["source_sha256"] != sources():
        raise ValueError("source or trial plan changed since freeze, keep this directory and start a new plan")
    if plan["assets_sha256"] != sha256(assets / "asset-manifest.json"):
        raise ValueError("assets changed after freeze")
    return plan


def execute(root, assets, plan, lane, lanes):
    """One owner per world. Optional separate processes can take disjoint lanes."""
    cases = plan["trials"][lane::lanes]
    for index, case in enumerate(cases, 1):
        directory = root / case["name"]
        if (directory / "summary.json").exists():
            print("retained", directory, flush=True)
            continue
        verify_plan(root, assets)
        args = options([*case["args"], "--assets", str(assets), "--output", str(directory)])
        print(f"[{index}/{len(cases)}] {case['name']} started", flush=True)
        started = time.perf_counter()
        result, _ = episode(args)
        # Each world owns cyclic robot/scene references and large native data.
        # Free the previous world before constructing another in this process.
        gc.collect()
        print(f"{case['name']}: {result['validated']}/{result['planned']}  "
              f"{result['sim_s']:.2f} sim s, {time.perf_counter() - started:.2f} wall s  "
              f"{result['outcomes']}  {result['hold'] or ''}", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "run", "report"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--assets", type=Path, default=Path("data/robot-assets/panda-a662de6"))
    parser.add_argument("--lane", type=int, default=0, help="zero-based partition index")
    parser.add_argument("--lanes", type=int, default=1, help="count of independent validation processes")
    args = parser.parse_args(argv)
    if not 0 <= args.lane < args.lanes:
        parser.error("expected 0 <= lane < lanes")
    if args.action == "freeze":
        freeze(args.root, args.assets)
        print(f"Registered {len(trials())} episodes in {args.root}")
        return
    plan = verify_plan(args.root, args.assets)
    if args.action == "run":
        execute(args.root, args.assets, plan, args.lane, args.lanes)
    else:
        from .report import report

        report(args.root, plan)
