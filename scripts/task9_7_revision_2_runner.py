"""Versioned, charged, resumable Task 9.7 Phase-B revision-2 diagnostics.

No search, v3 adoption, Task 10, historical evaluator edits, or implicit approval.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.experiments import task9_evaluator
from circuitpilot.parser import parse_ac_output
from circuitpilot.simulator import resolve_ngspice_executable, run_ngspice
from circuitpilot.sky130_pvt import task9_corner_config, task9_corner_model_paths, task9_runtime_paths
from circuitpilot.sky130_two_stage_ota import (
    DEVICE_ROLES, PFET_ROLES, generate_task7_op_netlist, parse_task7_operating_point,
    measure_task7_slew, measure_task7_stability, optional_minus_3db_bandwidth,
    parse_task7_transient,
)
from circuitpilot.task9_6_device_coordinates import preserve_device_coordinates
from circuitpilot.task9_6_local_diagnostic import diagnostic_op_netlist
from circuitpilot.task9_6_v2_evaluator import (
    APPROVED_BENCHMARK_V2_HASH, FROZEN_TASK7_CONFIG, canonicalize_v2_parameters,
)
from circuitpilot.task9_5_benchmark import benchmark_v2_hash
from circuitpilot.task9_5_evaluator import region_v2_evidence
from circuitpilot.task9_7_revision_2_budget import (
    AUTH_SHA256, PLAN, PLAN_SHA256, REV, BudgetExhausted, BudgetLedger,
)
from circuitpilot.task9_protocol import (
    CANONICAL_CORNER_ORDER, CORNER_BY_ID, DEFAULT_STATUSES,
    corner_constraint_components,
)
from task9_7_revision_2_check import (
    PHASE_A_SHA256, SAFE_PATH, check_netlist, kcl_tolerance, locate_boundary, render,
)


OUT = ROOT / "research_runs/task9_7_phase_b_revision_2"
LEDGER = OUT / "ledger.jsonl"
PLAN_DATA = json.loads(PLAN.read_text(encoding="utf-8"))
PHASE_A_PLAN = ROOT / "research/sky130/two_stage_ota/task9_7/execution_plan.json"
if sha256(PHASE_A_PLAN.read_bytes()).hexdigest() != PHASE_A_SHA256:
    raise RuntimeError("frozen Phase-A execution plan changed")
PHASE_A_DATA = json.loads(PHASE_A_PLAN.read_text(encoding="utf-8"))
QUANTITIES = ("id", "vgs", "vds", "vth", "vdsat", "gm", "gds")
TEMPERATURE = re.compile(r"Doing analysis at TEMP\s*=\s*([-+0-9.eE]+)")
SINGLE_TYPES = {"nfet": "sky130_fd_pr__nfet_01v8",
                "pfet": "sky130_fd_pr__pfet_01v8"}
ACT = PLAN_DATA["activity_process_allocations"]
IMPLEMENTATION_FILES = (
    "research/sky130/two_stage_ota/task9_7/revision_2/phase_b_authorization.json",
    "research/sky130/two_stage_ota/task9_7/revision_2/execution_plan_revision_2.json",
    "research/sky130/two_stage_ota/task9_7/revision_2/branch_current_splitter.cir.in",
    "research/sky130/two_stage_ota/task9_7/revision_2/branch_diode_mirror.cir.in",
    "scripts/task9_7_revision_2_check.py", "scripts/task9_7_revision_2_runner.py",
    "src/circuitpilot/task9_7_revision_2_budget.py",
    "tests/test_task9_7_revision_2_budget.py", "tests/test_task9_7_revision_2_runner.py",
)


def _verify_committed_implementation() -> str:
    status = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", *IMPLEMENTATION_FILES],
        cwd=ROOT, text=True)
    if status.strip():
        raise RuntimeError("approved protocol/authorization/runner has uncommitted edits")
    ancestor = subprocess.run(["git", "merge-base", "--is-ancestor",
                               "d170705ae034076bad8c817f513b516e92044310", "HEAD"],
                              cwd=ROOT, capture_output=True, check=False)
    if ancestor.returncode != 0:
        raise RuntimeError("frozen revision-2 protocol commit is not an ancestor")
    return subprocess.check_output(["git", "rev-parse", "HEAD"],
                                   cwd=ROOT, text=True).strip()


def _sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, sort_keys=True, indent=2, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def _case_dir(activity: str, case_id: str) -> Path:
    if activity not in ACT or not re.fullmatch(r"[a-z0-9_]+", case_id):
        raise ValueError("unapproved or unsafe case identifier")
    return OUT / "cases" / activity / case_id


def _model_vectors(instance: str, model: str) -> list[str]:
    return [f"@m.{instance}.m{model}[{quantity}]" for quantity in QUANTITIES]


def single_device_netlist(*, kind: str, gate_v: float, drain_v: float,
                          width_um: float, length_um: float, vdd_v: float,
                          temperature_c: float, invariant: str, nfet: str, pfet: str,
                          op_output: str, device_output: str) -> str:
    if kind not in SINGLE_TYPES or not all(math.isfinite(x) for x in
            (gate_v, drain_v, width_um, length_um, vdd_v, temperature_c)):
        raise ValueError("invalid standalone device parameters")
    if width_um <= 0 or length_um <= 0 or not 0.8 < vdd_v <= 2.0:
        raise ValueError("invalid standalone supply/geometry")
    if ((width_um, length_um) not in ((2.0, 0.3), (20.0, 1.0), (7.0, 0.6))
            or not 0 <= gate_v <= 1.2 or not -0.1 <= drain_v <= 0.8):
        raise ValueError("standalone device bias or geometry outside approved grid")
    if any(not SAFE_PATH.fullmatch(path) for path in
           (invariant, nfet, pfet, op_output, device_output)):
        raise ValueError("unsafe model/output path")
    # Gate/drain values are oriented relative to the source, never applied to
    # a diode-connected reference device.
    if kind == "nfet":
        sources = [f"VDR d 0 DC {drain_v:.12g}", f"VG g 0 DC {gate_v:.12g}",
                   "VS s 0 DC 0"]
        body = "0"
    else:
        sources = [f"VDR vdd d DC {drain_v:.12g}",
                   f"VG vdd g DC {gate_v:.12g}", "VS vdd s DC 0"]
        body = "vdd"
    model = SINGLE_TYPES[kind]
    return "\n".join([
        "* Task 9.7 revision 2 independent single-device OP",
        ".option scale=1u reltol=1e-3 abstol=1e-12 vntol=1e-6",
        ".param mc_mm_switch=0 mc_pr_switch=0",
        f'.include "{invariant}"', f'.include "{nfet}"', f'.include "{pfet}"',
        f".temp {temperature_c:.12g}", f"VDD vdd 0 DC {vdd_v:.12g}", *sources,
        f"XPROBE d g s {body} {model} W={width_um:.12g} L={length_um:.12g}",
        ".control", "set wr_singlescale", "set wr_vecnames", "op",
        f"wrdata {op_output} v(vdd) v(d) v(g) v(s) i(VS) i(VDR) i(VG) i(VDD)",
        f"wrdata {device_output} {' '.join(_model_vectors('xprobe', model))}",
        "quit", ".endc", ".end", "",
    ])


def _expected_export(netlist: str, index: int) -> list[str]:
    rows = [line.split() for line in netlist.splitlines() if line.startswith("wrdata ")]
    if len(rows) != 2 or index not in (0, 1):
        raise ValueError("netlist must export exactly OP and device vectors")
    return rows[index][2:]


def parse_wrdata(path: Path, expected: list[str]) -> dict[str, float]:
    """Strict single-row OP parser: exact named vector order, no silent fill."""
    lines = [line.split() for line in path.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    if len(lines) != 2 or lines[0][1:] != expected or len(lines[1]) != len(expected) + 1:
        raise ValueError(f"missing/swapped/extra output columns in {path}")
    numbers = [float(text) for text in lines[1]]
    if not all(math.isfinite(x) for x in numbers):
        raise ValueError(f"nonfinite OP output in {path}")
    return dict(zip(expected, numbers[1:]))


def _parse_op_files(netlist: str, op_path: Path, device_path: Path) -> tuple[dict[str, float], dict[str, float]]:
    return (parse_wrdata(op_path, _expected_export(netlist, 0)),
            parse_wrdata(device_path, _expected_export(netlist, 1)))


def _device_record(instance: str, model: str, nodes: tuple[str, str, str, str],
                   op: dict[str, float], device: dict[str, float]) -> dict[str, Any]:
    d, g, s, b = (0.0 if node == "0" else op[f"v({node})"] for node in nodes)
    internal = {quantity: device[f"@m.{instance}.m{model}[{quantity}]"]
                for quantity in QUANTITIES}
    pfet = "pfet" in model
    oriented_gate = s - g if pfet else g - s
    oriented_drain = s - d if pfet else d - s
    body_signed = b - s
    id_floor = max(1e-11, 1e-3 * abs(op.get("i(VS)", 0.0)))
    resolved = abs(internal["id"]) > id_floor
    oriented_vgs_match = abs(oriented_gate - internal["vgs"]) <= 1e-5
    oriented_vds_match = abs(oriented_drain - internal["vds"]) <= 1e-5
    # SKY130 official device details: NFET VBS in [-1.95,+0.3] V;
    # PFET VBS in [-0.1,+1.95] V, with oriented VGS/VDS in [0,1.95] V.
    body_range = (-0.1 <= body_signed <= 1.95 if pfet else
                  -1.95 <= body_signed <= 0.3)
    model_range = (0 <= oriented_gate <= 1.95 and 0 <= oriented_drain <= 1.95
                   and body_range)
    margin = internal["vds"] - internal["vdsat"]
    return {
        "instance": instance, "device_type": "pfet" if pfet else "nfet",
        "terminal_nodes": dict(zip(("D", "G", "S", "B"), nodes)),
        "external_terminal_voltages_v": dict(zip(("D", "G", "S", "B"), (d, g, s, b))),
        "external_signed_vgs_v": g - s, "external_signed_vds_v": d - s,
        "external_signed_vbs_v": body_signed,
        "external_oriented_gate_v": oriented_gate,
        "external_oriented_drain_v": oriented_drain,
        "model_internal": internal,
        "model_gate_coordinate_matches_external_oriented": oriented_vgs_match,
        "model_drain_coordinate_matches_external_oriented": oriented_vds_match,
        "model_range_external_forward_1p95v": model_range,
        "id_numerical_floor_a": id_floor,
        "id_resolved_above_floor": resolved,
        "gm_over_abs_id_inv_v": internal["gm"] / abs(internal["id"]) if resolved else None,
        "diagnostic_on_margin_v": internal["vgs"] - internal["vth"],
        "diagnostic_saturation_margin_v": margin,
        "diagnostic_model_saturation_10vntol": (internal["vds"] >= 0 and
                                               margin >= -1e-5),
        "v2_saturation_margin_1uv": (internal["vds"] >= 0 and
                                      margin >= -1e-6),
        "v2_on_condition": internal["vgs"] > internal["vth"] and internal["gm"] > 0,
    }


def parse_standalone(directory: Path, kind: str) -> dict[str, Any]:
    text = (directory / "circuit.cir").read_text(encoding="utf-8")
    op, internal = _parse_op_files(text, directory / "op.dat", directory / "device_op.dat")
    nodes = ("d", "g", "s", "vdd" if kind == "pfet" else "0")
    record = _device_record("xprobe", SINGLE_TYPES[kind], nodes, op, internal)
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = TEMPERATURE.search(log)
    if match is None or not math.isfinite(float(match.group(1))):
        raise ValueError("applied simulator temperature missing")
    return {"op": op, "device": record, "reported_temperature_c": float(match.group(1))}


def parse_branch(directory: Path, kind: str) -> dict[str, Any]:
    text = (directory / "circuit.cir").read_text(encoding="utf-8")
    op, internal = _parse_op_files(text, directory / "op.dat", directory / "device_op.dat")
    if kind == "splitter":
        identities = (("xm1", SINGLE_TYPES["nfet"], ("d1", "g1", "s1", "0")),
                      ("xm2", SINGLE_TYPES["nfet"], ("d2", "g2", "s2", "0")),
                      ("xmt", SINGLE_TYPES["nfet"], ("td", "gt", "0", "0")))
        current_names = ("i(VS1)", "i(VS2)", "i(VST)")
        currents = [op[name] for name in current_names]
        residuals = {"tail": {
            "residual_a": -currents[0] - currents[1] + currents[2],
            "tolerance_a": kcl_tolerance(currents)}}
    elif kind == "mirror":
        identities = (("xmref", SINGLE_TYPES["pfet"], ("dref", "gref", "sref", "vdd")),
                      ("xmout", SINGLE_TYPES["pfet"], ("dout_int", "gout", "sout", "vdd")))
        mirror = [op[name] for name in ("i(VDRREF)", "i(VGREF)", "i(VGOUT)", "i(VIR)")]
        output = [op[name] for name in ("i(VDR_OUT)", "i(VOUTD)")]
        reference = [op["i(VIR)"], 10e-6]
        residuals = {
            "mirror": {"residual_a": -mirror[0] + mirror[1] + mirror[2] + mirror[3],
                       "tolerance_a": kcl_tolerance(mirror)},
            "output": {"residual_a": -output[0] + output[1],
                       "tolerance_a": kcl_tolerance(output)},
            "reference_source": {"residual_a": -reference[0] + reference[1],
                                 "tolerance_a": kcl_tolerance(reference)},
            "diode_drain_gate_difference_v": {"residual_v": op["v(dref)"] - op["v(gref)"],
                                              "tolerance_v": 1e-5},
        }
    else:
        raise ValueError("unknown branch")
    devices = {name: _device_record(name, model, nodes, op, internal)
               for name, model, nodes in identities}
    accepted = all(abs(row.get("residual_a", row.get("residual_v", math.inf))) <=
                   row.get("tolerance_a", row.get("tolerance_v", 0.0))
                   for row in residuals.values())
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = TEMPERATURE.search(log)
    if match is None or not math.isfinite(float(match.group(1))):
        raise ValueError("branch applied temperature missing")
    return {"op": op, "devices": devices, "kcl": residuals,
            "kcl_pass": accepted, "reported_temperature_c": float(match.group(1))}


def _raw_hashes(directory: Path) -> dict[str, str]:
    return {path.name: _sha(path) for path in sorted(directory.iterdir())
            if path.is_file() and path.name not in
            ("result.json", "failure.json", "stage_result.json")}


def _model_paths_and_hashes(model: Any, corner_id: str) -> dict[str, str]:
    files = task9_corner_model_paths(model, CORNER_BY_ID[corner_id].process_corner)
    if not all(file.is_file() for file in files):
        raise ValueError("corner model fragment missing")
    return {name: _sha(file) for name, file in
            zip(("invariant", "nfet_corner", "pfet_corner"), files)}


def _case_result_if_complete(ledger: BudgetLedger, activity: str, case_id: str,
                             directory: Path, parser, *parser_args) -> dict[str, Any] | None:
    result_path = directory / "result.json"
    prior = next((item for item in ledger.starts.values() if item["case_id"] == case_id), None)
    if prior is None:
        if result_path.exists():
            raise RuntimeError("result has no charged process start")
        return None
    finish = ledger.finishes.get(prior["sequence"])
    if finish is None or finish.get("status") != "success":
        raise RuntimeError(f"prior launch not successful; no automatic rerun: {case_id}")
    if result_path.exists():
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if (result.get("sequence") != prior["sequence"] or
                result.get("raw_sha256") != _raw_hashes(directory)):
            raise RuntimeError("cached case evidence hash/ledger mismatch")
        return result
    if not (directory / "circuit.cir").is_file():
        raise RuntimeError("finished process has no archived netlist; manual recovery required")
    if _sha(directory / "circuit.cir") != prior["netlist_sha256"]:
        raise RuntimeError("recovery netlist hash mismatch")
    parsed = parser(directory, *parser_args)
    result = {"schema_version": "task9_7_revision_2_case_v1", "activity": activity,
              "case_id": case_id, "sequence": prior["sequence"],
              "parsed": parsed, "raw_sha256": _raw_hashes(directory),
              "recovered_without_new_process": True}
    atomic_json(result_path, result)
    return result


def _store_completed_case(ledger: BudgetLedger, activity: str, case_id: str,
                          directory: Path, parsed: dict[str, Any],
                          model_hashes: dict[str, str]) -> dict[str, Any]:
    start = next(item for item in ledger.starts.values() if item["case_id"] == case_id)
    result = {"schema_version": "task9_7_revision_2_case_v1", "activity": activity,
              "case_id": case_id, "sequence": start["sequence"],
              "parsed": parsed, "model_fragment_sha256": model_hashes,
              "raw_sha256": _raw_hashes(directory),
              "recovered_without_new_process": False}
    atomic_json(directory / "result.json", result)
    return result


def _run_standalone(ledger: BudgetLedger, frozen: Any, executable: str, *,
                    activity: str, case_id: str, corner_id: str, kind: str,
                    width_um: float, length_um: float, gate_v: float,
                    drain_v: float) -> dict[str, Any]:
    directory = _case_dir(activity, case_id)
    prior = _case_result_if_complete(ledger, activity, case_id, directory,
                                     parse_standalone, kind)
    if prior is not None:
        return prior
    corner = CORNER_BY_ID[corner_id]
    model_hashes = _model_paths_and_hashes(frozen.circuit_config.model, corner_id)
    try:
        with task9_runtime_paths(frozen.circuit_config.model, corner.process_corner,
                                 directory) as paths:
            text = single_device_netlist(
                kind=kind, gate_v=gate_v, drain_v=drain_v, width_um=width_um,
                length_um=length_um, vdd_v=corner.vdd_v,
                temperature_c=corner.temperature_c,
                invariant=paths.runtime_invariant, nfet=paths.runtime_corner,
                pfet=paths.runtime_pfet_corner, op_output=paths.runtime_op,
                device_output=paths.runtime_device)
            Path(paths.runtime_netlist).write_text(text, encoding="utf-8")
            ledger.run(activity, case_id, paths.runtime_netlist, executable=executable,
                       log_path=paths.runtime_log)
        parsed = parse_standalone(directory, kind)
        return _store_completed_case(ledger, activity, case_id, directory,
                                     parsed, model_hashes)
    except BaseException as exc:
        atomic_json(directory / "failure.json", {"case_id": case_id,
                    "error": f"{type(exc).__name__}: {exc}",
                    "raw_sha256": _raw_hashes(directory) if directory.exists() else {}})
        raise


def _run_branch(ledger: BudgetLedger, frozen: Any, executable: str, *,
                activity: str, case_id: str, corner_id: str,
                kind: str) -> dict[str, Any]:
    directory = _case_dir(activity, case_id)
    prior = _case_result_if_complete(ledger, activity, case_id, directory,
                                     parse_branch, kind)
    if prior is not None:
        return prior
    corner = CORNER_BY_ID[corner_id]
    model_hashes = _model_paths_and_hashes(frozen.circuit_config.model, corner_id)
    name = "branch_current_splitter.cir.in" if kind == "splitter" else "branch_diode_mirror.cir.in"
    try:
        with task9_runtime_paths(frozen.circuit_config.model, corner.process_corner,
                                 directory) as paths:
            text = render((REV / name).read_text(encoding="utf-8"),
                          vdd_v=corner.vdd_v, temperature_c=corner.temperature_c,
                          invariant_path=paths.runtime_invariant,
                          nfet_corner_path=paths.runtime_corner,
                          pfet_corner_path=paths.runtime_pfet_corner,
                          op_output_path=paths.runtime_op,
                          device_output_path=paths.runtime_device)
            check_netlist(kind, text, vdd_v=corner.vdd_v,
                          temperature_c=corner.temperature_c,
                          expected_includes=(paths.runtime_invariant,
                                             paths.runtime_corner, paths.runtime_pfet_corner))
            Path(paths.runtime_netlist).write_text(text, encoding="utf-8")
            ledger.run(activity, case_id, paths.runtime_netlist, executable=executable,
                       log_path=paths.runtime_log)
        parsed = parse_branch(directory, kind)
        return _store_completed_case(ledger, activity, case_id, directory,
                                     parsed, model_hashes)
    except BaseException as exc:
        atomic_json(directory / "failure.json", {"case_id": case_id,
                    "error": f"{type(exc).__name__}: {exc}",
                    "raw_sha256": _raw_hashes(directory) if directory.exists() else {}})
        raise


PREFLIGHT_CASES = (
    ("single", "pre_nfet_tt_nominal", "tt__nominal", "nfet"),
    ("single", "pre_pfet_ss_low", "ss__low_v_high_t", "pfet"),
    ("single", "pre_nfet_ff_high", "ff__high_v_low_t", "nfet"),
    ("single", "pre_pfet_fs_nominal", "fs__nominal", "pfet"),
    ("single", "pre_nfet_sf_low", "sf__low_v_high_t", "nfet"),
    ("single", "pre_pfet_tt_high", "tt__high_v_low_t", "pfet"),
    ("branch", "pre_splitter_tt_nominal", "tt__nominal", "splitter"),
    ("branch", "pre_mirror_tt_nominal", "tt__nominal", "mirror"),
)


def _validate_preflight(result: dict[str, Any], *, corner_id: str,
                        kind: str, case_type: str) -> None:
    parsed = result["parsed"]
    if case_type == "single":
        device = parsed["device"]
        if (abs(parsed["op"]["v(vdd)"] - CORNER_BY_ID[corner_id].vdd_v) > 1e-6
                or abs(parsed["reported_temperature_c"] - CORNER_BY_ID[corner_id].temperature_c) > 1e-6
                or not device["model_gate_coordinate_matches_external_oriented"]
                or not device["model_drain_coordinate_matches_external_oriented"]
                or not device["model_range_external_forward_1p95v"]
                or not device["id_resolved_above_floor"]
                or parsed["op"]["i(VS)"] <= 1e-11):
            raise RuntimeError(f"single-device coordinate/model/metering preflight failed: {result['case_id']}")
    else:
        if (abs(parsed["op"]["v(vdd)"] - CORNER_BY_ID[corner_id].vdd_v) > 1e-6
                or abs(parsed["reported_temperature_c"] - CORNER_BY_ID[corner_id].temperature_c) > 1e-6
                or not parsed["kcl_pass"] or any(
                not device["model_gate_coordinate_matches_external_oriented"]
                or not device["model_drain_coordinate_matches_external_oriented"]
                or not device["model_range_external_forward_1p95v"]
                for device in parsed["devices"].values())):
            raise RuntimeError(f"branch KCL/coordinate/model-range preflight failed: {result['case_id']}")


def preflight(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    if ledger.activity_counts["metering_coordinate_parser_preflight"] > 8:
        raise RuntimeError("preflight allocation already exceeded")
    # Hash every fragment in all five PDK process corners before any launch.
    fragments = {process: _model_paths_and_hashes(frozen.circuit_config.model,
                 f"{process}__nominal") for process in PLAN_DATA["process_corners"]}
    environment = {
        "schema_version": "task9_7_revision_2_environment_v1",
        "plan_sha256": PLAN_SHA256, "authorization_sha256": AUTH_SHA256,
        "protocol_commit": "d170705ae034076bad8c817f513b516e92044310",
        "implementation_commit": _verify_committed_implementation(),
        "runner_sha256": _sha(Path(__file__)),
        "budget_module_sha256": _sha(ROOT / "src/circuitpilot/task9_7_revision_2_budget.py"),
        "python": sys.version, "platform": platform.platform(),
        "ngspice_executable": executable, "ngspice_executable_sha256": _sha(Path(executable)),
        "model_tree_sha256": frozen.circuit_config.model.model_sha256(),
        "model_library_sha256": frozen.circuit_config.model.library_sha256(),
        "corner_fragment_sha256": fragments,
    }
    env_path = OUT / "environment.json"
    if env_path.exists() and json.loads(env_path.read_text(encoding="utf-8")) != environment:
        raise RuntimeError("environment changed on resume")
    atomic_json(env_path, environment)
    outcomes = []
    for case_type, case_id, corner_id, kind in PREFLIGHT_CASES:
        if case_type == "single":
            item = _run_standalone(ledger, frozen, executable,
                activity="metering_coordinate_parser_preflight", case_id=case_id,
                corner_id=corner_id, kind=kind, width_um=7, length_um=0.6,
                gate_v=1.2, drain_v=0.8)
        else:
            item = _run_branch(ledger, frozen, executable,
                activity="metering_coordinate_parser_preflight", case_id=case_id,
                corner_id=corner_id, kind=kind)
        _validate_preflight(item, corner_id=corner_id, kind=kind, case_type=case_type)
        outcomes.append({"case_id": case_id, "sequence": item["sequence"], "passed": True})
        atomic_json(OUT / "preflight_progress.json", {"passed": outcomes,
                    "ledger": ledger.summary()})
    atomic_json(OUT / "preflight_passed.json", {"schema_version":
                "task9_7_revision_2_preflight_pass_v1", "cases": outcomes,
                "environment_sha256": _sha(env_path), "ledger": ledger.summary()})


def _require_preflight() -> None:
    path = OUT / "preflight_passed.json"
    if not path.is_file():
        raise RuntimeError("eight charged preflight cases have not passed")
    record = json.loads(path.read_text(encoding="utf-8"))
    if (len(record.get("cases", [])) != 8 or
            any(not item["passed"] for item in record["cases"]) or
            record.get("environment_sha256") != _sha(OUT / "environment.json")):
        raise RuntimeError("preflight certificate invalid")


def _condition_id(corner_id: str) -> str:
    return corner_id.split("__", 1)[1]


def _calibration_strata():
    for kind in ("nfet", "pfet"):
        for corner_id in CANONICAL_CORNER_ORDER:
            for geometry_index, geometry in enumerate(PLAN_DATA["calibration"]["geometry_w_l_um"]):
                yield kind, corner_id, geometry_index, geometry


def _gate_case_name(prefix: str, sample_kind: str, index: int) -> str:
    return f"{prefix}_{sample_kind}_{index:02d}"


def _valid_forward_calibration(result: dict[str, Any], corner_id: str) -> bool:
    record = result["parsed"]["device"]
    return (record["model_gate_coordinate_matches_external_oriented"]
            and record["model_drain_coordinate_matches_external_oriented"]
            and record["model_range_external_forward_1p95v"]
            and abs(result["parsed"]["op"]["v(vdd)"] - CORNER_BY_ID[corner_id].vdd_v) <= 1e-6
            and abs(result["parsed"]["reported_temperature_c"]
                    - CORNER_BY_ID[corner_id].temperature_c) <= 1e-6)


def calibration(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    _require_preflight()
    activity = "independent_device_calibration"
    controls = PLAN_DATA["calibration"]["fixed_controls_oriented_gate_drain_v"]
    summaries = []
    strata = list(_calibration_strata())
    random.Random(PLAN_DATA["calibration"]["run_order_seed_only"]).shuffle(strata)
    for kind, corner_id, geometry_index, geometry in strata:
        prefix = f"cal_{kind}_{corner_id}_{geometry_index}"
        summary_path = OUT / "calibration" / f"{prefix}.json"
        if summary_path.exists():
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            if summary.get("plan_sha256") != PLAN_SHA256:
                raise RuntimeError("calibration checkpoint has wrong plan hash")
            for sampled in summary.get("boundary_observations", []) + summary.get("controls", []):
                if _case_result_if_complete(ledger, activity, sampled["case_id"],
                        _case_dir(activity, sampled["case_id"]), parse_standalone, kind) is None:
                    raise RuntimeError("calibration checkpoint has an uncharged sample")
            summaries.append(summary)
            continue
        sample_counter = 0
        observations = []
        def observe(gate: float) -> float:
            nonlocal sample_counter
            case_id = _gate_case_name(prefix, "boundary", sample_counter)
            sample_counter += 1
            result = _run_standalone(ledger, frozen, executable,
                activity=activity, case_id=case_id, corner_id=corner_id,
                kind=kind, width_um=geometry[0], length_um=geometry[1],
                gate_v=gate, drain_v=0.8)
            if not _valid_forward_calibration(result, corner_id):
                raise RuntimeError(f"forward calibration coordinate/range invalid: {case_id}")
            record = result["parsed"]["device"]
            observations.append({"case_id": case_id, "gate_v": gate,
                                 "on_margin_v": record["diagnostic_on_margin_v"]})
            return record["diagnostic_on_margin_v"]
        boundary, status = locate_boundary(observe)
        control_rows = []
        for index, (gate, drain) in enumerate(controls):
            case_id = _gate_case_name(prefix, "control", index)
            result = _run_standalone(ledger, frozen, executable,
                activity=activity, case_id=case_id, corner_id=corner_id,
                kind=kind, width_um=geometry[0], length_um=geometry[1],
                gate_v=gate, drain_v=drain)
            device = result["parsed"]["device"]
            label = ("reverse_control_rejected" if drain < 0 and
                     not device["model_range_external_forward_1p95v"] else
                     "reverse_control_unexpected_forward" if drain < 0 else
                     "forward_measured" if device["model_range_external_forward_1p95v"] else
                     "invalid_model_range")
            control_rows.append({"case_id": case_id, "oriented_gate_v": gate,
                "oriented_drain_v": drain, "label": label,
                "device": device})
        summary = {"schema_version": "task9_7_revision_2_calibration_stratum_v1",
            "plan_sha256": PLAN_SHA256, "stratum": prefix, "device_type": kind,
            "corner_id": corner_id, "geometry_w_l_um": geometry,
            "boundary_observations": observations, "boundary_status": status,
            "boundary_coverage_pass": status == "covered",
            "controls": control_rows,
            "all_negative_controls_rejected": all(
                row["label"] == "reverse_control_rejected" for row in control_rows
                if row["oriented_drain_v"] < 0),
            "process_count": len(boundary) + len(control_rows)}
        atomic_json(summary_path, summary)
        summaries.append(summary)
        print(f"calibration {len(summaries)}/60 {prefix} {status}", flush=True)
    if len(summaries) != 60 or ledger.activity_counts[activity] > 660:
        raise RuntimeError("calibration count/ledger mismatch")
    atomic_json(OUT / "calibration_summary.json", {
        "schema_version": "task9_7_revision_2_calibration_summary_v1",
        "plan_sha256": PLAN_SHA256, "strata": len(summaries),
        "coverage_pass_count": sum(item["boundary_coverage_pass"] for item in summaries),
        "coverage_failures": [{"stratum": item["stratum"], "status": item["boundary_status"]}
                              for item in summaries if not item["boundary_coverage_pass"]],
        "negative_control_rejection_count": sum(
            item["all_negative_controls_rejected"] for item in summaries),
        "ledger": ledger.summary()})


def branch_diagnostics(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    _require_preflight()
    activity = "independent_branch_kcl_probes"
    rows = []
    cases = [(corner_id, kind) for corner_id in CANONICAL_CORNER_ORDER
             for kind in ("splitter", "mirror")]
    random.Random(PLAN_DATA["branch_probes"]["run_order_seed_only"]).shuffle(cases)
    for corner_id, kind in cases:
        case_id = f"branch_{kind}_{corner_id}"
        result = _run_branch(ledger, frozen, executable, activity=activity,
                             case_id=case_id, corner_id=corner_id, kind=kind)
        parsed = result["parsed"]
        if (not parsed["kcl_pass"] or
                abs(parsed["op"]["v(vdd)"] - CORNER_BY_ID[corner_id].vdd_v) > 1e-6 or
                abs(parsed["reported_temperature_c"] - CORNER_BY_ID[corner_id].temperature_c) > 1e-6):
            raise RuntimeError(f"branch metering or applied corner failed: {case_id}")
        rows.append({"case_id": case_id, "corner_id": corner_id,
                     "kcl_pass": parsed["kcl_pass"],
                     "sequence": result["sequence"]})
        print(f"branch {len(rows)}/30 {case_id}", flush=True)
    atomic_json(OUT / "branch_summary.json", {
        "schema_version": "task9_7_revision_2_branch_summary_v1",
        "plan_sha256": PLAN_SHA256, "cases": rows,
        "kcl_pass_count": sum(item["kcl_pass"] for item in rows),
        "ledger": ledger.summary()})


def freeze_rule_or_no_rule() -> None:
    """No OTA-role H1 threshold has independent design support in the approved plan."""
    _require_preflight()
    calibration_path = OUT / "calibration_summary.json"
    branch_path = OUT / "branch_summary.json"
    if not calibration_path.is_file() or not branch_path.is_file():
        raise RuntimeError("independent calibration and branch probes must finish before freeze")
    frozen = {
        "schema_version": "task9_7_revision_2_rule_freeze_v1",
        "plan_sha256": PLAN_SHA256,
        "status": "no_complete_H1_rule",
        "reason": "No independently justified seven-role Id/gm/gmId or inversion hard threshold; physical-state labels are diagnostic only.",
        "physical_state_rule": "model_forward_range_0_to_1p95_v_and_oriented_vds_minus_vdsat_ge_minus_10uv",
        "v2_rule_unchanged": "model_vgs_gt_vth_and_model_vds_ge_vdsat_minus_1uv_per_frozen_v2",
        "calibration_summary_sha256": _sha(calibration_path),
        "branch_summary_sha256": _sha(branch_path),
        "checker_sha256": _sha(ROOT / "scripts/task9_7_revision_2_check.py"),
        "runner_sha256": _sha(Path(__file__)),
        "holdout_opened": False, "known_best_opened": False,
    }
    path = OUT / "rule_freeze.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != frozen:
            raise RuntimeError("frozen rule/no-rule record changed; no holdout opening")
    else:
        atomic_json(path, frozen)
    seal = OUT / "rule_freeze.sha256"
    digest = _sha(path)
    if seal.exists() and seal.read_text(encoding="ascii").strip() != digest:
        raise RuntimeError("rule-freeze hash seal mismatch")
    if not seal.exists():
        seal.write_text(digest + "\n", encoding="ascii")


def _require_rule_freeze() -> str:
    path = OUT / "rule_freeze.json"
    seal = OUT / "rule_freeze.sha256"
    if not path.is_file() or not seal.is_file() or seal.read_text(encoding="ascii").strip() != _sha(path):
        raise RuntimeError("rule/no-rule freeze absent or changed")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") != "no_complete_H1_rule" or data.get("plan_sha256") != PLAN_SHA256:
        raise RuntimeError("unapproved rule freeze")
    return _sha(path)


def holdout(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    freeze_hash = _require_rule_freeze()
    activity = "sealed_device_holdout"
    rows = []
    cases = [(kind, corner_id, index, gate, drain)
             for kind in ("nfet", "pfet") for corner_id in CANONICAL_CORNER_ORDER
             for index, (gate, drain) in enumerate(PLAN_DATA["holdout"]["oriented_gate_drain_v"])]
    random.Random(PLAN_DATA["holdout"]["run_order_seed_only"]).shuffle(cases)
    for kind, corner_id, index, gate, drain in cases:
        case_id = f"holdout_{kind}_{corner_id}_{index:02d}"
        result = _run_standalone(ledger, frozen, executable,
            activity=activity, case_id=case_id, corner_id=corner_id,
            kind=kind, width_um=7, length_um=0.6,
            gate_v=gate, drain_v=drain)
        if (abs(result["parsed"]["op"]["v(vdd)"] - CORNER_BY_ID[corner_id].vdd_v) > 1e-6
                or abs(result["parsed"]["reported_temperature_c"]
                       - CORNER_BY_ID[corner_id].temperature_c) > 1e-6):
            raise RuntimeError(f"holdout applied corner failed: {case_id}")
        device = result["parsed"]["device"]
        expected_negative = drain < 0
        correctly_rejected = (not device["model_range_external_forward_1p95v"])
        rows.append({"case_id": case_id, "sequence": result["sequence"],
            "expected_reverse_control": expected_negative,
            "reverse_control_correctly_rejected":
            correctly_rejected if expected_negative else None,
            "diagnostic_state": "reverse" if correctly_rejected else
            "forward_model_saturation_compatible" if
            device["diagnostic_model_saturation_10vntol"] else
            "forward_insufficient_vdsat_margin",
            "ota_role_sufficiency": "undefined"})
        if len(rows) % 15 == 0:
            print(f"holdout {len(rows)}/180", flush=True)
    atomic_json(OUT / "holdout_summary.json", {
        "schema_version": "task9_7_revision_2_holdout_summary_v1",
        "plan_sha256": PLAN_SHA256, "rule_freeze_sha256": freeze_hash,
        "scope": "standalone_device_measurement_and_physical_state_only_not_ota_role",
        "cases": rows,
        "negative_controls_correctly_rejected": sum(
            item["reverse_control_correctly_rejected"] is True for item in rows),
        "negative_control_count": sum(item["expected_reverse_control"] for item in rows),
        "ledger": ledger.summary()})


def _best_parameters() -> dict[str, float | int]:
    path = ROOT / "research/sky130/two_stage_ota/task9_6/phase_b_results.json"
    record = json.loads(path.read_text(encoding="utf-8"))["best_exact_candidate"]
    parameters, corrections = canonicalize_v2_parameters(record["parameters"])
    if corrections:
        raise RuntimeError("best-design parameters changed during canonicalization")
    digest = sha256(json.dumps(parameters, sort_keys=True, separators=(",", ":"),
                               allow_nan=False).encode("utf-8")).hexdigest()
    if (digest != PHASE_A_DATA["parent_task9_6_best_parameter_sha256"] or
            digest != record["parameter_sha256"] or
            record["matrix_sha256"] != PHASE_A_DATA["parent_task9_6_best_full_matrix_sha256"]):
        raise RuntimeError("Task 9.6 known best-design identity changed")
    return parameters


def parse_best_design(directory: Path, corner_id: str) -> dict[str, Any]:
    operating = parse_task7_operating_point(directory / "op.dat", directory / "device_op.dat")
    extra_path = directory / "diagnostic_op.dat"
    model_names = [SINGLE_TYPES["pfet"] if role in PFET_ROLES else SINGLE_TYPES["nfet"]
                   for role in DEVICE_ROLES]
    expected = ["v(mirror)", "i(VDD)"] + [
        f"@m.xm{index}.m{model}[id]"
        for index, model in enumerate(model_names, start=1)]
    extra = parse_wrdata(extra_path, expected)
    nodes = {
        "gnd": 0.0, "vdd": operating.supply_voltage_v,
        "vin_plus": operating.input_positive_voltage_v,
        "vin_minus": operating.input_negative_voltage_v,
        "stage1_out": operating.stage1_voltage_v, "vout": operating.output_voltage_v,
        "tail": operating.tail_voltage_v, "tail_bias": operating.tail_bias_v,
        "second_load_bias": operating.second_load_bias_v,
        "mirror": extra["v(mirror)"],
    }
    devices = {}
    for index, (role, model) in enumerate(zip(DEVICE_ROLES, model_names), start=1):
        internal_id = extra[f"@m.xm{index}.m{model}[id]"]
        record = preserve_device_coordinates(role, nodes,
            operating.device_quantities[role], model_id_raw_a=internal_id)
        gate = float(record["external_device_oriented_gate_v"])
        drain = float(record["external_device_oriented_drain_v"])
        body = float(record["external_signed_vbs_v"])
        raw = record["model_internal_raw"]
        margin = float(raw["vds"]) - float(raw["vdsat"])
        record["diagnostic_saturation_10vntol"] = raw["vds"] >= 0 and margin >= -1e-5
        body_range = (-0.1 <= body <= 1.95 if role in PFET_ROLES else
                      -1.95 <= body <= 0.3)
        record["external_forward_model_range_1p95v"] = (
            0 <= gate <= 1.95 and 0 <= drain <= 1.95 and body_range)
        record["model_internal_id_numerical_floor_a"] = 1e-11
        record["model_internal_id_resolved"] = abs(internal_id) > 1e-11
        devices[role] = record
    valid, statuses = region_v2_evidence(operating.device_quantities)
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = TEMPERATURE.search(log)
    if match is None:
        raise ValueError("best-design OP reported temperature missing")
    corner = CORNER_BY_ID[corner_id]
    if (abs(operating.supply_voltage_v - corner.vdd_v) > 1e-6
            or abs(float(match.group(1)) - corner.temperature_c) > 1e-6):
        raise ValueError("best-design OP wrong applied corner")
    return {"corner_id": corner_id, "node_voltages_v": nodes,
            "signed_supply_current_a": extra["i(VDD)"],
            "devices": devices, "v2_device_status": statuses,
            "v2_op_region_pass": valid,
            "diagnostic_all_model_ranges_verified": all(
                item["external_forward_model_range_1p95v"] for item in devices.values()),
            "reported_temperature_c": float(match.group(1)),
            "branch_current_limitation":
            "Only supply current is externally sensed; per-device model Id is not an external branch meter."}


def best_design_op(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    freeze_hash = _require_rule_freeze()
    parameters = _best_parameters()
    activity = "best_full_design_fresh_15_corner_device_op"
    rows = []
    for corner_id in CANONICAL_CORNER_ORDER:
        case_id = f"best_op_{corner_id}"
        directory = _case_dir(activity, case_id)
        prior = _case_result_if_complete(ledger, activity, case_id, directory,
                                         parse_best_design, corner_id)
        if prior is None:
            corner = CORNER_BY_ID[corner_id]
            model_hashes = _model_paths_and_hashes(frozen.circuit_config.model, corner_id)
            try:
                with task9_runtime_paths(frozen.circuit_config.model, corner.process_corner,
                                         directory) as paths:
                    config = task9_corner_config(frozen.circuit_config, corner)
                    text = generate_task7_op_netlist(config, parameters,
                        invariant_path=paths.runtime_invariant,
                        nfet_corner_path=paths.runtime_corner,
                        pfet_corner_path=paths.runtime_pfet_corner,
                        op_output_path=paths.runtime_op,
                        device_op_output_path=paths.runtime_device)
                    extra_path = str(Path(paths.runtime_netlist).with_name("diagnostic_op.dat")).replace("\\", "/")
                    text = diagnostic_op_netlist(text, extra_path, config)
                    Path(paths.runtime_netlist).write_text(text, encoding="utf-8")
                    ledger.run(activity, case_id, paths.runtime_netlist,
                               executable=executable, log_path=paths.runtime_log)
                parsed = parse_best_design(directory, corner_id)
                prior = _store_completed_case(ledger, activity, case_id, directory,
                                              parsed, model_hashes)
            except BaseException as exc:
                atomic_json(directory / "failure.json", {"case_id": case_id,
                    "error": f"{type(exc).__name__}: {exc}",
                    "raw_sha256": _raw_hashes(directory) if directory.exists() else {}})
                raise
        rows.append({"corner_id": corner_id, "case_id": case_id,
                     "sequence": prior["sequence"], "v2_op_region_pass":
                     prior["parsed"]["v2_op_region_pass"],
                     "model_range_verified":
                     prior["parsed"]["diagnostic_all_model_ranges_verified"]})
        print(f"best-design OP {len(rows)}/15 {corner_id}", flush=True)
    atomic_json(OUT / "best_design_op_summary.json", {
        "schema_version": "task9_7_revision_2_best_op_summary_v1",
        "plan_sha256": PLAN_SHA256, "rule_freeze_sha256": freeze_hash,
        "known_best_parameter_sha256": PHASE_A_DATA["parent_task9_6_best_parameter_sha256"],
        "corners": rows, "v2_op_region_pass_count": sum(
            item["v2_op_region_pass"] for item in rows),
        "model_range_verified_count": sum(item["model_range_verified"] for item in rows),
        "ledger": ledger.summary()})


@contextmanager
def _meter_historical_stage(ledger: BudgetLedger, activity: str,
                            case_id: str) -> Iterator[None]:
    """Scope the old execution function's only simulator call through our WAL."""
    original = task9_evaluator.run_ngspice
    if original is not run_ngspice:
        raise RuntimeError("historical stage simulator boundary already replaced")
    def metered(netlist_path, **kwargs):
        return ledger.run(activity, case_id, Path(netlist_path),
                          executable=kwargs["executable"], log_path=Path(kwargs["log_path"]))
    task9_evaluator.run_ngspice = metered
    try:
        yield
    finally:
        task9_evaluator.run_ngspice = original


def _recover_performance_stage(directory: Path, corner_id: str, kind: str,
                               frozen: Any) -> dict[str, Any]:
    """Reparse completed raw data after a crash; never relaunch a finished case."""
    metrics: dict[str, Any] = {}
    statuses: dict[str, Any] = {}
    evidence: dict[str, Any] = {}
    if kind == "op":
        op = parse_task7_operating_point(directory / "op.dat", directory / "device_op.dat")
        metrics = {"dc_power_w": op.dc_power_w, "supply_current_a": op.supply_current_a,
                   "output_dc_voltage": op.output_voltage_v,
                   "stage1_dc_voltage": op.stage1_voltage_v}
        evidence = {"measured_supply_voltage_v": op.supply_voltage_v,
                    "device_quantities": {role: dict(values)
                                           for role, values in op.device_quantities.items()}}
    elif kind == "ac":
        stability = measure_task7_stability(parse_ac_output(directory / "data.dat"))
        response = parse_ac_output(directory / "data.dat")
        metrics = {"dc_gain_db": stability.dc_gain_db, "ugf_hz": stability.ugf_hz,
                   "ugf_lower_bound_hz": stability.ugf_lower_bound_hz,
                   "phase_margin_deg": stability.phase_margin_deg,
                   "minus_3db_bandwidth_hz": optional_minus_3db_bandwidth(response)}
        statuses = {"ugf_status": stability.ugf_status.value,
                    "phase_margin_status": stability.phase_margin_status.value,
                    "ugf_crossing_count": stability.crossing_count}
    elif kind == "transient":
        corner = CORNER_BY_ID[corner_id]
        slew = measure_task7_slew(parse_task7_transient(directory / "data.dat"),
                                  task9_corner_config(frozen.circuit_config, corner))
        metrics = {"positive_slew_v_per_s": slew.positive_slew_v_per_s,
                   "negative_slew_v_per_s": slew.negative_slew_v_per_s}
        statuses = {"positive_slew_status": slew.positive_status.value,
                    "negative_slew_status": slew.negative_status.value}
    else:
        raise ValueError("unknown performance stage")
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = TEMPERATURE.search(log)
    if match is None:
        raise ValueError("stage temperature missing on recovery")
    return {"kind": kind, "corner_id": corner_id, "metrics": metrics,
            "statuses": statuses, "evidence": evidence,
            "error": None, "reported_temperature_c": float(match.group(1)),
            "recovered_by_raw_reparse": True}


def _performance_stage(ledger: BudgetLedger, frozen: Any, executable: str,
                       corner_id: str, kind: str) -> dict[str, Any]:
    activity = "optional_fresh_full_45_analysis_performance"
    case_id = f"perf_{corner_id}_{kind}"
    directory = OUT / "performance" / corner_id / kind
    record_path = directory / "stage_result.json"
    prior = next((item for item in ledger.starts.values() if item["case_id"] == case_id), None)
    if prior is not None:
        finish = ledger.finishes.get(prior["sequence"])
        if finish is None or finish["status"] != "success":
            raise RuntimeError("incomplete/failed prior performance stage; cannot rerun")
        if record_path.is_file():
            result = json.loads(record_path.read_text(encoding="utf-8"))
            if (result["sequence"] != prior["sequence"] or
                    result["raw_sha256"] != _raw_hashes(directory)):
                raise RuntimeError("performance checkpoint/raw hash mismatch")
            if (result["parsed"]["error"] is not None or
                    result["parsed"]["reported_temperature_c"] is None or
                    abs(result["parsed"]["reported_temperature_c"]
                        - CORNER_BY_ID[corner_id].temperature_c) > 1e-6):
                raise RuntimeError("prior measured performance stage failed its parser/temperature gate")
            return result
        if not (directory / "circuit.cir").is_file() or _sha(directory / "circuit.cir") != prior["netlist_sha256"]:
            raise RuntimeError("performance recovery netlist missing/mismatch")
        parsed = _recover_performance_stage(directory, corner_id, kind, frozen)
    else:
        before = ledger.process_count
        with _meter_historical_stage(ledger, activity, case_id):
            measured = task9_evaluator.execute_real_pvt_stage(
                kind, base_config=frozen.circuit_config, corner_id=corner_id,
                parameters=_best_parameters(), directory=directory,
                executable=executable, timeout_seconds=30,
                start_frequency_hz=frozen.ngspice_config.start_frequency_hz,
                stop_frequency_hz=frozen.ngspice_config.stop_frequency_hz,
                points_per_decade=frozen.ngspice_config.points_per_decade)
        if ledger.process_count != before + 1:
            raise RuntimeError("historical stage returned without exactly one charged simulator start")
        prior = ledger.starts[before + 1]
        parsed = {"kind": kind, "corner_id": corner_id,
                  "metrics": measured.metrics, "statuses": measured.statuses,
                  "evidence": measured.evidence, "error": measured.error,
                  "reported_temperature_c": measured.reported_temperature_c,
                  "recovered_by_raw_reparse": False}
    result = {"schema_version": "task9_7_revision_2_performance_stage_v1",
              "case_id": case_id, "sequence": prior["sequence"],
              "parsed": parsed, "raw_sha256": _raw_hashes(directory)}
    atomic_json(record_path, result)
    if parsed["error"] is not None:
        raise RuntimeError(f"fresh performance stage failed: {case_id}: {parsed['error']}")
    if (parsed["reported_temperature_c"] is None or
            abs(parsed["reported_temperature_c"] - CORNER_BY_ID[corner_id].temperature_c) > 1e-6):
        raise RuntimeError(f"fresh performance applied temperature unverified: {case_id}")
    return result


def performance_retest(ledger: BudgetLedger, frozen: Any, executable: str) -> None:
    _require_rule_freeze()
    if benchmark_v2_hash() != APPROVED_BENCHMARK_V2_HASH or benchmark_v2_hash() != PLAN_DATA["benchmark_v2_hash"]:
        raise RuntimeError("frozen benchmark v2 hash changed")
    rows = []
    for corner_id in CANONICAL_CORNER_ORDER:
        per_stage = {}
        for kind in ("op", "ac", "transient"):
            result = _performance_stage(ledger, frozen, executable, corner_id, kind)
            per_stage[kind] = result["parsed"]
            print(f"fresh performance {len(rows) * 3 + len(per_stage)}/45 {corner_id} {kind}", flush=True)
        metrics = {}
        statuses = dict(DEFAULT_STATUSES)
        for stage in per_stage.values():
            metrics.update(stage["metrics"])
            statuses.update(stage["statuses"])
        op = per_stage["op"]
        region_pass, device_statuses = region_v2_evidence(
            op["evidence"]["device_quantities"])
        metrics["operating_region_valid"] = float(region_pass)
        components = corner_constraint_components(metrics, statuses)
        applied = (abs(op["evidence"]["measured_supply_voltage_v"]
                       - CORNER_BY_ID[corner_id].vdd_v) <= 1e-6
                   and all(abs(stage["reported_temperature_c"]
                               - CORNER_BY_ID[corner_id].temperature_c) <= 1e-6
                           for stage in per_stage.values()))
        performance_components = {name: value for name, value in components.items()
                                  if name != "operating_region"}
        rows.append({"corner_id": corner_id, "metrics": metrics,
                     "statuses": statuses, "v2_device_status": device_statuses,
                     "v2_region_pass": region_pass,
                     "frozen_performance_components": performance_components,
                     "measured_performance_pass":
                     applied and all(value <= 0 for value in performance_components.values()),
                     "applied_corner_verified": applied,
                     "v2_corner_pass": applied and all(value <= 0 for value in components.values()),
                     "stage_sequence": {kind: result["sequence"] for kind, result in
                                        ((key, json.loads((OUT / "performance" / corner_id / key /
                                                  "stage_result.json").read_text(encoding="utf-8")))
                                         for key in ("op", "ac", "transient"))}})
    atomic_json(OUT / "performance_summary.json", {
        "schema_version": "task9_7_revision_2_fresh_full_performance_v1",
        "plan_sha256": PLAN_SHA256, "benchmark_v2_hash": APPROVED_BENCHMARK_V2_HASH,
        "fresh_analysis_count": 45, "corner_count": 15, "corners": rows,
        "all_frozen_performance_pass": all(row["measured_performance_pass"] for row in rows),
        "v2_full_witness": all(row["v2_corner_pass"] for row in rows),
        "ledger": ledger.summary()})


def _evidence_manifest() -> dict[str, Any]:
    files = []
    for path in sorted(OUT.rglob("*")):
        if not path.is_file() or path.name in ("ledger.lock", "evidence_manifest.json"):
            continue
        files.append({"path": path.relative_to(OUT).as_posix(),
                      "bytes": path.stat().st_size, "sha256": _sha(path)})
    return {"schema_version": "task9_7_revision_2_evidence_manifest_v1",
            "plan_sha256": PLAN_SHA256, "files": files,
            "file_count": len(files), "total_bytes": sum(item["bytes"] for item in files)}


def _checkpoint_state(ledger: BudgetLedger, stage: str,
                      error: str | None = None) -> None:
    status = {"schema_version": "task9_7_revision_2_run_status_v1",
              "plan_sha256": PLAN_SHA256, "authorization_sha256": AUTH_SHA256,
              "stage": stage, "error": error,
              "phase_b_diagnostics_only": True, "v3_adopted": False,
              "task10_gate_open": False, "ledger": ledger.summary()}
    atomic_json(OUT / "run_status.json", status)
    atomic_json(OUT / "evidence_manifest.json", _evidence_manifest())


def finalize(ledger: BudgetLedger) -> None:
    expected = ("preflight_passed.json", "calibration_summary.json",
                "branch_summary.json", "rule_freeze.json", "holdout_summary.json",
                "best_design_op_summary.json", "performance_summary.json")
    missing = [name for name in expected if not (OUT / name).is_file()]
    if missing:
        raise RuntimeError(f"cannot finalize incomplete diagnostics: {missing}")
    best = json.loads((OUT / "best_design_op_summary.json").read_text(encoding="utf-8"))
    performance = json.loads((OUT / "performance_summary.json").read_text(encoding="utf-8"))
    calibration_result = json.loads((OUT / "calibration_summary.json").read_text(encoding="utf-8"))
    holdout_result = json.loads((OUT / "holdout_summary.json").read_text(encoding="utf-8"))
    if performance["fresh_analysis_count"] != 45 or len(best["corners"]) != 15:
        raise RuntimeError("best OP or full matrix count incomplete")
    conclusion = "C_evidence_insufficient_for_complete_OTA_role_rule"
    result = {
        "schema_version": "task9_7_revision_2_phase_b_results_v1",
        "plan_sha256": PLAN_SHA256, "authorization_sha256": AUTH_SHA256,
        "protocol_commit": "d170705ae034076bad8c817f513b516e92044310",
        "completed": {"preflight": 8, "calibration_strata": calibration_result["strata"],
                      "branch_cases": 30, "holdout_cases": len(holdout_result["cases"]),
                      "best_device_op_corners": len(best["corners"]),
                      "fresh_performance_analyses": performance["fresh_analysis_count"]},
        "calibration_boundary_coverage_pass_count": calibration_result["coverage_pass_count"],
        "calibration_boundary_coverage_failures": calibration_result["coverage_failures"],
        "holdout_negative_control_rejection_count":
            holdout_result["negative_controls_correctly_rejected"],
        "holdout_negative_control_count": holdout_result["negative_control_count"],
        "best_15_corner_v2_op_region_pass_count": best["v2_op_region_pass_count"],
        "best_15_corner_model_range_verified_count": best["model_range_verified_count"],
        "candidate_H1": "not_defined_no_independent_role_threshold",
        "candidate_counterfactual_full_classification": "undefined",
        "fresh_performance_pass": performance["all_frozen_performance_pass"],
        "frozen_v2_full_witness": performance["v2_full_witness"],
        "frozen_v2_failed_corners": [row["corner_id"] for row in performance["corners"]
                                      if not row["v2_corner_pass"]],
        "conclusion": conclusion,
        "v3_adopted": False, "task10_gate_open": False,
        "ledger": ledger.summary()}
    atomic_json(OUT / "final_results.json", result)
    lines = [
        "# Task 9.7 Phase-B revision 2 — measured results", "",
        f"Approved plan SHA-256: `{PLAN_SHA256}`. Protocol commit: `d170705ae034076bad8c817f513b516e92044310`.", "",
        "This is a diagnostic run, not a v3 adoption or Task 10 release.", "",
        "## Completion and budget", "",
        f"Preflight 8/8; calibration {calibration_result['strata']}/60 strata; branches 30/30; "
        f"holdout {len(holdout_result['cases'])}/180; fresh seven-device OP "
        f"{len(best['corners'])}/15; independent performance "
        f"{performance['fresh_analysis_count']}/45 analyses.", "",
        f"Charged starts: {ledger.process_count}/1010 allocated; simulator seconds: "
        f"{ledger.simulator_seconds:.3f}/3600. The unallocated 90 processes were not used.", "",
        "## Distinct conclusions", "",
        f"- Frozen v2: {best['v2_op_region_pass_count']}/15 fresh diagnostic OP corners pass "
        f"the unchanged region test; independent Full v2 witness: "
        f"**{performance['v2_full_witness']}**. Failed Full corners: "
        f"{', '.join(result['frozen_v2_failed_corners']) or 'none'}.",
        f"- Device-state calibration: observed boundary coverage "
        f"{calibration_result['coverage_pass_count']}/60 strata; "
        f"negative holdout controls correctly rejected "
        f"{holdout_result['negative_controls_correctly_rejected']}/"
        f"{holdout_result['negative_control_count']}. Best-design model range verified "
        f"{best['model_range_verified_count']}/15 corners. Details and uncertainty are in raw case JSON.",
        "- Counterfactual H1: **undefined**. No independent seven-role adequacy threshold "
        "was established; the isolated-device holdout does not validate OTA role sufficiency.",
        f"- Fresh measured performance (separate 45 analyses): "
        f"**{performance['all_frozen_performance_pass']}** against frozen performance limits.", "",
        "## Decision", "",
        "C — evidence remains insufficient for a complete independently validated OTA-role "
        "region rule. Retain v2 unchanged as the formal benchmark, without claiming its "
        "physical correctness has been proved. Any v3 adoption or further experiment "
        "requires separate approval; Task 10 stays closed.", "",
        "Raw netlists, logs, outputs, parsed cases, environment, hash manifest, and "
        "append-only charged ledger are under `research_runs/task9_7_phase_b_revision_2/`.", "",
    ]
    (OUT / "FINAL_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    _checkpoint_state(ledger, "complete")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "run"))
    args = parser.parse_args()
    if args.command == "status":
        with BudgetLedger(LEDGER) as ledger:
            print(json.dumps(ledger.summary(), indent=2))
        return
    _verify_committed_implementation()
    executable = resolve_ngspice_executable("ngspice")
    if executable is None:
        raise RuntimeError("ngspice unavailable; no charged run started")
    frozen = load_experiment_config(FROZEN_TASK7_CONFIG)
    with BudgetLedger(LEDGER) as ledger:
        current_stage = "preflight"
        try:
            preflight(ledger, frozen, executable)
            _checkpoint_state(ledger, "preflight_passed")
            current_stage = "calibration"
            calibration(ledger, frozen, executable)
            _checkpoint_state(ledger, "calibration_complete")
            current_stage = "branch_diagnostics"
            branch_diagnostics(ledger, frozen, executable)
            _checkpoint_state(ledger, "branch_diagnostics_complete")
            current_stage = "rule_freeze"
            freeze_rule_or_no_rule()
            _checkpoint_state(ledger, "rule_or_no_rule_frozen")
            current_stage = "holdout"
            holdout(ledger, frozen, executable)
            _checkpoint_state(ledger, "holdout_complete")
            current_stage = "best_design_op"
            best_design_op(ledger, frozen, executable)
            _checkpoint_state(ledger, "best_design_op_complete")
            current_stage = "fresh_performance_45"
            performance_retest(ledger, frozen, executable)
            _checkpoint_state(ledger, "fresh_performance_complete")
            current_stage = "finalize"
            finalize(ledger)
        except BaseException as exc:
            _checkpoint_state(ledger, f"stopped_at_{current_stage}",
                              f"{type(exc).__name__}: {exc}")
            raise


if __name__ == "__main__":
    main()
