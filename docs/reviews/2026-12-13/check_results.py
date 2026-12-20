"""Read-only checks of selected historical tables. No simulator, PDK or project imports."""

import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import subprocess


ROOT = Path(__file__).resolve().parents[3]
OTA = ROOT / "research/sky130/two_stage_ota"
TASK6 = OTA.parent / "differential_amplifier/task6/results"
TASK9 = OTA / "task9/results"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_bytes())


def git_blobs():
    output = subprocess.check_output(
        ["git", "ls-tree", "-r", "-z", "HEAD"], cwd=ROOT, timeout=30
    )
    records = (line.split(b"\t", 1) for line in output.split(b"\0") if line)
    return {name.decode(): info.split()[2].decode() for info, name in records}


def blob_id(data):
    # This checkout uses Git SHA-1 object IDs. Evidence always uses the original SHA-256.
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def inventory(directory, blobs):
    files = read_json(directory / "file_hashes.json")["files"]
    entries = ([(row["path"], row["sha256"]) for row in files]
               if isinstance(files, list) else list(files.items()))
    result = {"entries": len(entries), "sha256_mismatches": []}
    if blobs is not None:
        result.update(same_bytes=0, crlf_to_lf_only=0, other_or_absent=[])
    for name, expected in entries:
        path = (directory / name).resolve()
        require(path.is_relative_to(directory), f"Unexpected inventory path {name}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            result["sha256_mismatches"].append(name)
        if blobs is not None:
            head = blobs.get(path.relative_to(ROOT).as_posix())
            if blob_id(raw) == head:
                result["same_bytes"] += 1
            elif blob_id(raw.replace(b"\r\n", b"\n")) == head:
                result["crlf_to_lf_only"] += 1
            else:
                result["other_or_absent"].append(name)
    return result


def rmst(observations, horizon):
    """Integrate the Kaplan-Meier curve, keeping ties in the risk set at event time."""
    require(0 < horizon <= max(t for t, _ in observations), "Unsupported horizon")
    survival, area, previous = 1.0, 0.0, 0.0
    for time in sorted({t for t, _ in observations if t <= horizon}):
        area += survival * (time - previous)
        risk = sum(t >= time for t, _ in observations)
        events = sum(t == time and event for t, event in observations)
        survival *= 1 - events / risk
        previous = time
    return area + survival * (horizon - previous)


def summarize(groups):
    horizon = min(max(t for t, _ in obs) for obs in groups.values())
    return {"common_horizon": horizon, "groups": {
        name: {"n": len(obs), "events_all_followup": sum(e for _, e in obs),
               "rmst": rmst(obs, horizon)} for name, obs in groups.items()
    }}


def task6():
    with (TASK6 / "formal_equal_cost/statistics/run_results.csv").open(
        encoding="utf-8-sig", newline=""
    ) as stream:
        rows = list(csv.DictReader(stream))
    groups, wall = {}, {}
    for row in rows:
        key = row["evaluation_policy"]
        event = row["event_observed"] == "true"
        field = "expensive_ac_time_to_first_feasible" if event else "expensive_ac_censor_time"
        groups.setdefault(key, []).append((float(row[field]), event))
        wall.setdefault(key, []).append(float(row["total_runtime"]))
    return {**summarize(groups), "median_total_runtime_s": {
        k: statistics.median(v) for k, v in wall.items()
    }}


def time_results(rows):
    groups = {}
    for row in rows:
        event = row["event_observed"]
        time = row["ngspice_time_to_first_feasible" if event else "accumulated_ngspice_seconds"]
        groups.setdefault(row["policy"], []).append((time, event))
    return summarize(groups)


def savings(rows):
    times = {(r["method"], r["seed"], r["policy"]): r["accumulated_ngspice_seconds"]
             for r in rows}
    values, seeds = [], {}
    for method, seed, policy in sorted(times):
        if policy == "full":
            value = 100 * (1 - times[method, seed, "hierarchical"] / times[method, seed, "full"])
            seeds.setdefault(seed, []).append(value)
            values.append(value)
    # Supplementary sensitivity only. The original report used method/seed pairs.
    blocks = [statistics.fmean(seeds[s]) for s in sorted(seeds)]
    rng = random.Random(92009)
    draws = [statistics.fmean(blocks[rng.randrange(len(blocks))] for _ in blocks)
             for _ in range(10_000)]
    q = statistics.quantiles(draws, n=1000, method="inclusive")
    return {"pairs": len(values), "mean_pct": statistics.fmean(values),
            "median_pct": statistics.median(values), "seed_blocks": len(blocks),
            "exploratory_seed_block_ci95_mean_pct": [q[24], q[974]]}


def task9(design):
    folder = TASK9 / design
    rows = read_json(folder / "cell_summaries.json")
    expected = {(m, s, p) for m in ("random", "de", "bo", "tpe")
                for s in range(3 if design == "smoke" else 10) for p in ("full", "hierarchical")}
    found = {(r["method"], r["seed"], r["policy"]) for r in rows}
    require(found == expected and len(found) == len(rows), f"Cell mismatch in {design}")
    index = {r["experiment_id"]: r for r in rows}
    require(len(index) == len(rows), f"Duplicate experiment ID in {design}")
    totals = {k: [0, 0, 0.0, 0] for k in index}
    params = {"full": set(), "hierarchical": set()}
    shadow, positives, false_rejections = 0, 0, 0
    compressed = design == "equal_simulation_time"
    source = folder / ("evaluations.csv.gz" if compressed else "evaluations.csv")
    opener = gzip.open if compressed else open
    with opener(source, "rt", encoding="utf-8-sig", newline="") as stream:
        for r in csv.DictReader(stream):
            key = r["experiment_id"]
            summary, cell = index[key], totals[key]
            require(all(str(summary[f]) == r[f] for f in ("method", "seed", "policy", "run_id")),
                    f"Run identity mismatch in {key}")
            cell[0] += 1
            require(int(r["iteration"]) == cell[0], f"Iteration gap in {key}")
            cell[1] += int(r["process_calls"])
            cell[2] += float(r["accumulated_ngspice_seconds"])
            cell[3] += r["is_feasible"].lower() == "true"
            params[r["policy"]].add(tuple(sorted(json.loads(r["parameters"]).items())))
            if r["shadow_validation_performed"].lower() == "true":
                shadow += 1
                positives += r["shadow_full_is_feasible"].lower() == "true"
                false_rejections += r["shadow_false_rejection"].lower() == "true"
    for key, (count, calls, seconds, feasible) in totals.items():
        row = index[key]
        require(row["completed"] and row["candidate_count"] == count
                and row["process_calls"] == calls and row["feasible_candidates"] == feasible
                and row["event_observed"] == (feasible > 0)
                and math.isclose(row["accumulated_ngspice_seconds"], seconds, rel_tol=0, abs_tol=1e-6),
                f"Summary mismatch in {key}")
    result = {"cells": len(rows), "records": sum(c[0] for c in totals.values())}
    for policy in params:
        group = [r for r in rows if r["policy"] == policy]
        result[policy] = {
            "candidates": sum(r["candidate_count"] for r in group),
            "distinct_parameters": len(params[policy]),
            "processes": sum(r["process_calls"] for r in group),
            "median_ngspice_s": statistics.median(r["accumulated_ngspice_seconds"] for r in group),
            "cap_hits": sum(r["candidate_count"] == r["candidate_cap"] for r in group),
            "successful_runs": sum(r["event_observed"] for r in group),
        }
    if design == "smoke":
        result.update(shadow_checks=shadow, shadow_positives=positives, false_rejections=false_rejections)
    elif compressed:
        result["time_to_feasible"] = time_results(rows)
    else:
        result["paired_savings"] = savings(rows)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-head", action="store_true", help="Also read git ls-tree for HEAD")
    blobs = git_blobs() if parser.parse_args().compare_head else None
    tables = {"task6": TASK6, "task8": OTA / "task8", "task9": OTA / "task9"}
    checks = {k: inventory(v, blobs) for k, v in tables.items()}
    print(json.dumps({"inventory": checks}, indent=2))
    require(not any(v["sha256_mismatches"] for v in checks.values()),
            "Working file hashes differ. Inspect the checkout before interpreting results.")
    print(json.dumps({
        "task6_ac_calls": task6(),
        "task8_seconds": time_results(read_json(
            OTA / "task8/results/equal_simulation_time/cell_summaries.json")),
        "task9": {d: task9(d) for d in ("smoke", "equal_candidate", "equal_simulation_time")},
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
