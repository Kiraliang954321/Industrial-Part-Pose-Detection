"""Summarise every preregistered trial, including rejected and unprocessed jobs."""

from collections import Counter, defaultdict

from yolo_conveyor.orientation.common import sha256

from ..recording import _range, _wilson, write_json
from .audit import audit_run, digest, inspect_movie, require
from .cli import options


def fraction(x, n):
    return {"x": x, "n": n, "fraction": x / n if n else None, "wilson95": _wilson(x, n)}


def quantities(jobs):
    """Pose metrics are conditional on obtaining a corresponding observation."""
    physical = [j["physical"] for j in jobs]
    poses = [p for r in physical for p in r.get("poses", [])]
    return {
        "success": fraction(sum(j["physical_success"] for j in jobs), len(jobs)),
        "outcomes": dict(Counter(j["state"] for j in jobs)),
        "observations": len(poses),
        "correct_face": fraction(sum(p["face_correct"] for p in poses), len(poses)),
        "correct_recipe": fraction(sum(p["recipe_correct"] for p in poses), len(poses)),
        "center_mm": _range([p["center_mm"] for p in poses]),
        "axis_deg": _range([p["axis_deg"] for p in poses if p["axis_deg"] is not None]),
        "phase_error_deg": _range([p["phase_error_deg"] for p in poses if "phase_error_deg" in p]),
        "b_phase_deg": _range([p["phase_to_target_deg"] for p in poses
                               if p["zone"] == "B" and "phase_to_target_deg" in p]),
        "fit_count": sum(r.get("assembled", False) for r in physical),
        "radial_mm": _range([r["radial_mm"] for r in physical if "radial_mm" in r]),
        "engaged_mm": _range([r["engaged_mm"] for r in physical if "engaged_mm" in r]),
        "tilt_deg": _range([r["tilt_deg"] for r in physical if "tilt_deg" in r]),
    }


def supply(scans, jobs):
    items = [p for scan in scans for p in scan["items"]]
    stock = [p for p in items if p["expected"] != "unknown"]
    unknown = [p for p in items if p["expected"] == "unknown"]
    found = [p for p in stock if p["predicted"] not in (None, "unknown")]
    confusion = Counter((p["expected"], p["predicted"] or "missing") for p in items)
    picks = [j["physical"] for j in jobs if "target" in j["physical"]]
    return {
        "visible_known_by_world": [sum(p["expected"] != "unknown" and p["predicted"] is not None
                                       for p in s["items"]) for s in scans],
        "classified": fraction(len(found), len(stock)),
        "correct_recipe": fraction(sum(p["predicted"] == p["expected"] for p in found), len(stock)),
        "correct_face": fraction(sum(p["face"] == p["expected_face"] for p in found), len(stock)),
        "eligible_first_scan": fraction(sum(not p["reason"] for p in found), len(stock)),
        "missed_or_uncertain": len(stock) - len(found),
        "wrong_class": sum(p["expected"] != p["predicted"] for p in found),
        "spurious": sum(scan["extra"] for scan in scans),
        "unknown_deferred": fraction(sum(p["predicted"] == "unknown" and bool(p.get("reason"))
                                         for p in unknown), len(unknown)),
        "oblique_exclusions": sum(bool(p.get("occluded")) for p in stock),
        "confusion": {f"{expected}/{actual}": n for (expected, actual), n in sorted(confusion.items())},
        "correct_actual_pick": fraction(sum(r.get("correct_pick", False) for r in picks), len(picks)),
        "correct_pick_per_plan": fraction(sum(r.get("correct_pick", False) for r in picks), len(jobs)),
    }


def throughput(serial, parallel):
    require(serial["world"] == parallel["world"], "initial conditions do not match")
    base = serial["validated_per_sim_min"]
    gain = parallel["validated_per_sim_min"] / base - 1 if base else None
    safe = (parallel["validated"] >= serial["validated"]
            and not any(parallel[k] or serial[k] for k in
                        ("wrong_accepts", "wrong_permits", "failed_fits_at_release", "collisions")))
    return {"seed": serial["seed"], "serial": serial, "parallel": parallel,
            "gain": gain, "no_regression": safe, "target_met": safe and gain is not None and gain >= .15}


def performance(config, facts, summary, example):
    run = {k: summary[k] for k in ("validated", "planned", "sim_s", "wall_s", "cycle_s",
                                    "validated_per_sim_min", "wrong_accepts", "wrong_permits",
                                    "failed_fits_at_release", "collisions")}
    initial = [s["initial"] for s in facts["stock"]]
    run["world"] = digest([config["xml_sha256"], initial])
    run["seed"] = config["seed"]
    run["overlap_example"] = example
    run.update({k: v for k, v in summary["activity"].items() if k != "triple_intervals"})
    return run


def report(root, plan):
    missing = [c["name"] for c in plan["trials"] if not (root / c["name"] / "summary.json").exists()]
    require(not missing, f"cannot score an incomplete plan: {missing}")
    groups, conditions, modes = defaultdict(list), defaultdict(list), defaultdict(dict)
    scans, edge, rows, hashes = [], [], [], {}
    assets = None
    movie = None
    optical = {}
    for case in plan["trials"]:
        group, name, seed = case["group"], case["name"], case["seed"]
        directory = root / name
        config, facts, summary, events, counts, example, inventory = audit_run(directory, plan, case)
        hashes[name] = inventory
        requested = options(case["args"])
        for key, value in vars(requested).items():
            if key not in ("assets", "output"):
                require(config[key] == value, f"{name}: unexpected {key}")
        runtime = {k: config[k] for k in ("mujoco", "numpy", "opencv", "python", "platform", "dt",
                                             "robot_commit", "assets_sha256", "calibration_id", "recipes")}
        if assets is None:
            assets = runtime
        require(runtime == assets, f"{name}: changed runtime")
        jobs = facts["jobs"]
        groups[group].extend(jobs)
        waits = Counter()
        for event in events:
            if event["event"] == "wait_end":
                waits[f"{event['arm']}/{event['resource']}"] += event["wait_s"]
        row = {
            "name": name, "group": group, "seed": seed,
            **{k: summary[k] for k in ("planned", "validated", "outcomes", "sim_s", "wall_s", "hold",
                                        "wrong_permits", "collisions", "wrong_accepts", "failed_fits_at_release")},
            "actions": counts, "backpressure_s": dict(waits),
            "path_wait_s": sum(e["wait_s"] for e in events if e["event"] == "path_resumed"),
            "peak_force_n": max((e["force_n"] for e in events if e["event"] == "wrist"), default=None),
            "peak_torque_nm": max((e["torque_nm"] for e in events if e["event"] == "wrist"), default=None),
            "parts": [{k: j[k] for k in ("job", "recipe", "state", "owner", "last_owner", "reason",
                                         "physical_success")} | {k: j["physical"].get(k) for k in (
                                             "correct_pick", "fixture", "isolated", "radial_mm",
                                             "slip_mm", "observed_slip_mm")} for j in jobs],
        }
        rows.append(row)
        if group in ("parallel", "serial", "movie"):
            modes[seed][group] = performance(config, facts, summary, example)
            optical[name] = digest(inventory["rgb"])
            if group == "parallel":
                scans.append(facts["scans"][0] if facts["scans"] else {
                    "items": [{"expected": s["initial"]["recipe"], "predicted": None}
                              for s in facts["stock"]], "extra": 0})
            if group == "movie":
                movie = inspect_movie(directory, summary["sim_s"])
                movie["seed"] = seed
        if group == "normal":
            conditions[f"{config['recipe']}/{config['face']}"].extend(jobs)
        if group == "edge":
            initial = facts["stock"][0]["initial"]
            edge.append({"seed": seed, "axis": initial["axis"], "tilt_deg": initial["tilt_deg"],
                         "tipped": counts.get("tipped", 0), "recovered": counts.get("recovered", 0),
                         "success": jobs[0]["physical_success"]})
    pairs = [throughput(data["serial"], data["parallel"]) for data in modes.values()]
    master = modes[movie["seed"]]
    movie["same_world"] = master["movie"]["world"] == master["parallel"]["world"]
    movie["same_activity"] = (hashes[f"movie-{movie['seed']}"]["activity.csv"]
                              == hashes[f"parallel-{movie['seed']}"]["activity.csv"])
    movie["same_rgb"] = optical[f"movie-{movie['seed']}"] == optical[f"parallel-{movie['seed']}"]
    totals = {}
    for policy in ("serial", "parallel"):
        accepted = sum(p[policy]["validated"] for p in pairs)
        elapsed = sum(p[policy]["sim_s"] for p in pairs)
        totals[policy] = {"validated": accepted, "sim_s": elapsed,
                          "validated_per_sim_min": 60 * accepted / elapsed}
    base = totals["serial"]["validated_per_sim_min"]
    totals["gain"] = totals["parallel"]["validated_per_sim_min"] / base - 1 if base else None
    results = {
        "design": plan["design"], "plan_sha256": sha256(root / "plan.json"), "runtime": assets,
        "registered_episodes": len(rows), "source_sha256": digest(plan["source_sha256"]),
        "registered_jobs": sum(row["planned"] for row in rows),
        "all_outcomes": dict(Counter(s for row in rows for s in row["outcomes"])),
        "supply_first_scans": supply(scans, groups["parallel"]),
        "groups": {k: quantities(jobs) for k, jobs in groups.items()},
        "normal_by_recipe_face": {k: quantities(jobs)["success"] for k, jobs in conditions.items()},
        "edge_trials": edge, "pairs": pairs, "totals": totals, "movie": movie,
        "safety": {k: sum(row[k] for row in rows) for k in
                   ("wrong_permits", "wrong_accepts", "failed_fits_at_release", "collisions")},
        "episodes": rows,
    }
    write_json(root / "manifest.json", hashes)
    write_json(root / "validation.json", results)
    print(f"{len(rows)} episodes audited, {movie['decoded']} movie frames decoded")
    print("Results:", root / "validation.json")
    return results
