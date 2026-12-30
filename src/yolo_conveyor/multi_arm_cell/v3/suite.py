"""Pre-register matched worlds and run each in a separate MuJoCo process."""

import argparse
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from yolo_conveyor.orientation.common import sha256

from ..recording import write_json
from ..v2.audit import digest, read, require
from .cli import destination, episode, options, sources


def cases():
    for seed in (9301, 9302):
        yield f"baseline-{seed}", ["--scenario", "complex", "--count", "4", "--seed", str(seed),
                                   "--parallel", "--baseline", "--stills"]
    for seed, count in ((8411, 4), (8412, 3), (8416, 6)):
        yield f"stack-{seed}", ["--scenario", "stack", "--count", str(count),
                                "--seed", str(seed), "--stills"]
    for seed, recipe, angle, marked in (
        (8305, "gear", 52.8, False), (8307, "gear_l", 78.9, False),
        (8301, "gear", 34.7, True), (8304, "gear", 71.6, True),
        (8318, "gear_l", 22.3, True), (8319, "gear_l", 82.8, True),
    ):
        prefix = "marked" if marked else "incline"
        yield f"{prefix}-{seed}", ["--scenario", "incline", "--angle-deg", str(angle),
                                   "--recipe", recipe, "--seed", str(seed), "--stills",
                                   *(["--datum"] if marked else [])]
        if marked:
            yield f"marked-inverted-{seed}", [
                "--scenario", "incline", "--angle-deg", f"{180-angle:.1f}",
                "--recipe", recipe, "--seed", str(seed), "--stills", "--datum"]
    for recipe in ("gear", "gear_l"):
        yield f"mesh-{recipe}", ["--scenario", "single", "--recipe", recipe, "--process", "mesh",
                                 "--seed", "42", "--stills"]
    for seed in (42, 9302):
        flags = ["--scenario", "single", "--recipe", "bearing", "--seed", str(seed)]
        yield f"markedBack-{seed}", [*flags, "--face", "back", "--datum"]
        yield f"missing-{seed}", [*flags, "--datum", "--fault", "missing-code"]
        yield f"blocked-{seed}", [*flags, "--process", "force", "--shaft-offset-mm", "1.5"]
        for process in ("press", "thread", "force"):
            yield f"{process}-{seed}", [*flags, "--process", process, "--stills"]
        for gap in (10, 25, 40):
            yield f"precision-{gap}-{seed}", [*flags, "--process", "precision",
                                              "--clearance-um", str(gap), "--stills"]
    for seed in (9301, 9302):
        for mode in ("serial", "parallel"):
            yield f"complex-{seed}-{mode}", ["--scenario", "complex", "--count", "4",
                                               "--seed", str(seed), "--" + mode, "--stills"]
    for seed in (9311, 9312):
        yield f"mixed-{seed}", ["--scenario", "mixed", "--count", "4", "--seed", str(seed)]
    for seed in (9321, 9322, 9341, 9342):
        for face in ("side", "tilt6", "tilt10"):
            yield f"{face}-{seed}", ["--scenario", "single", "--recipe", "gear",
                                     "--face", face, "--seed", str(seed), "--stills"]
    for seed in (9331, 9332):
        yield f"offset-{seed}", ["--scenario", "single", "--recipe", "bearing",
                                 "--shaft-offset-mm", "7", "--seed", str(seed)]
        for fault in ("wrong-phase", "occluded", "wrong-recipe", "drop"):
            yield f"{fault}-{seed}", ["--scenario", "single", "--recipe", "gear",
                                      "--fault", fault, "--seed", str(seed)]


def freeze(root):
    root.mkdir(parents=True, exist_ok=False)
    plan = {"cases": dict(cases()), "source_sha256": sources(),
            "assets_sha256": sha256(options([]).assets / "asset-manifest.json")}
    write_json(root / "plan.json", plan)
    (root / "plan.sha256").write_text(digest(plan), encoding="ascii")
    return plan


def check(root):
    plan = read(root / "plan.json")
    require(digest(plan) == (root / "plan.sha256").read_text(encoding="ascii"), "plan changed")
    require(plan["source_sha256"] == sources() and plan["cases"] == dict(cases()), "source or cases changed")
    return plan


def run_case(root, key):
    plan = check(root)
    args = options([*plan["cases"][key], "--output", str(root / key)])
    result, _ = episode(args)
    return result["outcomes"], result["hold"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=3)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args(argv)
    root = args.output or destination("suite")
    print(root.resolve(), flush=True)
    if not args.report_only:
        plan = freeze(root)
        os.environ["OPENBLAS_NUM_THREADS"] = "1"
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            runs = {pool.submit(run_case, root, key): key for key in plan["cases"]}
            for future in as_completed(runs):
                print(runs[future], future.result(), flush=True)
    from .report import report
    result = report(root, check(root))
    print(result["safety"], "paired gain", result["paired"]["gain"], "passed", result["passed"])
    return 0 if result["passed"] else 2
