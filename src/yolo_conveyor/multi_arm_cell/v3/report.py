"""Offline scoring. No MuJoCo handles or controller callbacks."""

from collections import Counter
from statistics import mean

from ..recording import _range, _wilson, write_json
from ..v2.audit import audit_run, digest, require
from .cli import options


def rate(flags):
    flags = list(flags)
    x, n = sum(map(bool, flags)), len(flags)
    return {"x": x, "n": n, "wilson95": _wilson(x, n)}


def distribution(values):
    values = list(values)
    return {"mean": mean(values), **_range(values)} if values else None


def score(rows):
    # First supply scan only. Missing detections remain in the denominator.
    stock = [s for r in rows for s in r["stock"] if s["recipe"] != "unknown"]
    jobs = [j for r in rows for j in r["jobs"]]
    poses = [p for j in jobs for p in j["physical"].get("poses", []) if p["zone"] == "A"]
    elapsed = sum(r["sim_s"] for r in rows)
    completed = sum(r["validated"] for r in rows)
    return {
        "completed": rate(j["physical_success"] for j in jobs),
        "assembled": rate(j["physical"].get("assembled") and j["physical"].get("fit_at_release")
                          for j in jobs),
        "recognition": {k: rate(s["prediction"] == k for s in stock if s["recipe"] == k)
                        for k in ("bearing", "gear", "gear_l")},
        "coverage": rate(s["prediction"] in ("bearing", "gear", "gear_l") for s in stock),
        "face": rate(s["observed"] == s["actual"] for s in stock if s["actual"] != "side"),
        "edge": rate(s["observed"] == "side" for s in stock if s["actual"] == "side"),
        "corrected": rate(s["handoff"] for s in stock if s["actual"] != "front"),
        "axis_deg": distribution(p["axis_deg"] for p in poses if p["axis_deg"] is not None),
        "tilt_error_deg": distribution(p["tilt_error_deg"] for p in poses if "tilt_error_deg" in p),
        "phase_deg": distribution(j["physical"]["phase_error_deg"] for j in jobs
                                  if "phase_error_deg" in j["physical"]),
        "center_mm": distribution(p["center_mm"] for p in poses),
        "cycle_s": distribution(j["end_s"] - j["start_s"] for j in jobs if j["physical_success"]),
        "sim_s": elapsed, "validated_per_sim_min": 60 * completed / elapsed,
        "triple_fraction": sum(r["triple_fraction"] * r["sim_s"] for r in rows) / elapsed,
    }


def summarize(config, facts, summary, counts, example):
    jobs = facts["jobs"]
    physical = {j["job"]: j["physical"] for j in jobs}
    first = {s["body"]: s for s in facts["scans"][0]["items"]} if facts["scans"] else {}
    stock = []
    for item in facts["stock"]:
        raw = item["initial"]
        tilt = raw["tilt_deg"]
        scan = first.get(item["body"], {})
        stock.append({"recipe": raw["recipe"], "initial_deg": tilt,
                      "actual": "front" if tilt < 15 else "back" if tilt > 165 else "side",
                      "prediction": scan.get("predicted"), "observed": scan.get("face"),
                      "occluded": scan.get("occluded"),
                      "handoff": physical.get(item["job"], {}).get("handoff_ok", False)})
    fault = config["fault"]
    passed = summary["validated"] == summary["planned"]
    if fault == "missing-code":
        passed = bool(summary["hold"] and counts.get("datum_unavailable") and not counts.get("released"))
    if fault == "wrong-phase":
        passed = (summary["outcomes"] == ["REJECTED"] and counts.get("locator_contact", 0) > 0
                  and not counts.get("released") and jobs[0]["physical"].get("isolated", False))
    if fault in ("wrong-recipe", "drop"):
        passed = bool(summary["hold"] and not counts.get("released")
                      and counts.get("recipe_rejected" if fault == "wrong-recipe" else "injection"))
    if fault == "occluded":
        passed = bool(counts.get("reinspect") and (passed or (
            summary["hold"] and not counts.get("released"))))
    if config["shaft_offset_mm"]:
        passed = bool(counts.get("blocked") and not counts.get("released")
                      and jobs[0]["physical"].get("isolated"))
    a = summary["activity"]
    return {"passed": passed, "seed": config["seed"], "parallel": config["parallel"],
            "world": digest([config["xml_sha256"], [s["initial"] for s in facts["stock"]]]),
            "stock": stock, "jobs": jobs, "events": counts, "overlap": example,
            "triple_fraction": a["three_effective_fraction"], "longest_s": a["longest_triple_s"],
            "busy_s": a["busy_s"], "waiting_s": a["waiting_s"],
            **{k: summary[k] for k in ("sim_s", "validated", "planned", "wall_s", "outcomes",
                                      "hold", "validated_per_sim_min", "cycle_s")}}


def compare(rows):
    groups = {}
    for key, row in rows.items():
        if key.startswith("complex-"):
            groups.setdefault(row["seed"], {})[row["parallel"]] = row
    for pair in groups.values():
        require(set(pair) == {True, False} and pair[True]["world"] == pair[False]["world"]
                and pair[True]["planned"] == pair[False]["planned"], "unmatched pair")
    serial, parallel = [score([pair[p] for pair in groups.values()]) for p in (False, True)]
    base = serial["validated_per_sim_min"]
    return {"serial": serial, "parallel": parallel,
            "gain": parallel["validated_per_sim_min"] / base - 1 if base else None}


def report(root, plan):
    rows, inventory = {}, {}
    safety = Counter()
    for name, flags in plan["cases"].items():
        args = options(flags)
        config, facts, summary, _, counts, example, files = audit_run(
            root / name, plan, {"seed": args.seed})
        for key, value in vars(args).items():
            if key not in ("output", "assets"):
                require(config[key] == value, f"{name}: changed {key}")
        rows[name] = summarize(config, facts, summary, counts, example)
        inventory[name] = files
        for key in ("wrong_permits", "wrong_accepts", "collisions", "failed_fits_at_release"):
            safety[key] += summary[key]
    paired = compare(rows)
    baseline = [r for k, r in rows.items() if k.startswith("baseline-")]
    optimized = [rows[f"complex-{r['seed']}-parallel"] for r in baseline]
    for before, after in zip(baseline, optimized):
        require(before["world"] == after["world"] and before["planned"] == after["planned"],
                "unmatched baseline")
    old = score(baseline)
    current = paired["parallel"]
    paired.update(baseline=old,
                  optimization_gain=(current["validated_per_sim_min"] / old["validated_per_sim_min"] - 1
                                     if old["validated_per_sim_min"] else None),
                  r3_busy_s=[sum(r["busy_s"]["R3"] for r in group) for group in (baseline, optimized)])
    groups = {prefix: score([r for k, r in rows.items() if k.startswith(prefix + "-")])
              for prefix in ("mixed", "side", "tilt6", "tilt10", "incline", "marked", "markedBack",
                             "stack", "mesh", "press", "thread", "force", "precision")}
    coded = [d for k, r in rows.items() if k.startswith("marked")
             for j in r["jobs"] for d in j["physical"].get("datum", [])]
    datum = {k: distribution(d[k] for d in coded) for k in ("rotation_deg", "center_mm")}
    datum["count"] = len(coded)
    datum["absolute_yaw_error_deg"] = distribution(
        abs(d["yaw_deg"]) for d in coded if d["zone"] in ("B", "D1", "D2", "D3"))
    groups["stack"]["pick_identity"] = rate(
        j["physical"].get("correct_pick") for k, r in rows.items() if k.startswith("stack-")
        for j in r["jobs"])
    # Count each undisturbed initial scene once for vision and correction.
    normal = [v for k, v in rows.items()
              if k.endswith("-parallel") or k.startswith(("mixed-", "side-", "tilt6-", "tilt10-"))]
    quality = score(normal)
    result = {"plan_sha256": digest(plan), "safety": dict(safety), "paired": paired,
              "normal_quality": {k: quality[k] for k in ("recognition", "coverage", "face", "edge",
                                                         "corrected", "axis_deg", "center_mm",
                                                         "tilt_error_deg", "phase_deg", "assembled")},
              "groups": groups, "datum": datum, "runs": rows,
              "passed": all(r["passed"] for r in rows.values()) and not any(safety.values())
              and (paired["optimization_gain"] or 0) > 0 and current["triple_fraction"] > old["triple_fraction"]
              and (paired["gain"] or 0) > 0 and all(r["longest_s"] >= 1 for k, r in rows.items()
                                                   if k.endswith("-parallel"))
              and all(r["events"].get("recovered") for k, r in rows.items()
                      if k.startswith(("side-", "tilt6-", "tilt10-")))}
    write_json(root / "manifest.json", inventory)
    write_json(root / "validation.json", result)
    return result
