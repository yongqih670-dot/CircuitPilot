"""Candidate-only netlist instrumentation and strict file parsing; no execution."""

from __future__ import annotations

from hashlib import sha256
import json
from math import log10
from pathlib import Path
import re
from typing import Any, Mapping

from circuitpilot.experiments.config import load_experiment_config

from circuitpilot.parser import parse_ac_output
from circuitpilot.sky130_pvt import task9_corner_config
from circuitpilot.sky130_two_stage_ota import (
    DEVICE_ROLES, PFET_ROLES, generate_task7_ac_netlist, generate_task7_op_netlist,
    generate_task7_transient_netlist, measure_task7_slew, measure_task7_stability,
    parse_task7_transient,
)
from circuitpilot.task9_protocol import CORNER_BY_ID
from circuitpilot.task9_9_evaluator import measurement_payload
from circuitpilot.task9_9_model_validity import EvidenceProblem, finite
from circuitpilot.task9_9_spec import canonical_parameters, digest, expected_identity, load_requirements
from circuitpilot.task9_9_spec import ROOT
from circuitpilot.task7_protocol import TASK7_COMPONENT_HASHES, task7_component_hashes
from circuitpilot.task9_9_accounting import seconds

PARSER_VERSION = "task9_9_parser_a1_v2"
NODES = tuple(load_requirements()["evaluation_validity_conditions"]["required_node_fields"])
MODEL_FIELDS = ("vgs", "vds", "vth", "vdsat", "id", "gm", "gds")
FILE_ROLES = {
    "op": {"data": "op_nodes.dat", "device": "op_devices.dat"},
    "ac": {"data": "data.dat", "bias_nodes": "ac_bias_nodes.dat", "bias_device": "ac_bias_devices.dat"},
    "transient": {"data": "data.dat", "terminal_trace": "terminal_trace.dat"},
}


def model_columns(config: Any) -> list[str]:
    return [f"@m.xm{i}.m{config.pfet_device_name if role in PFET_ROLES else config.nfet_device_name}[{field}]"
            for i, role in enumerate(DEVICE_ROLES, 1) for field in MODEL_FIELDS]


def electrical_lines(netlist: str) -> list[str]:
    return netlist.split(".control", 1)[0].splitlines()


def generate_candidate_netlist(kind: str, *, base_config: Any, corner_id: str,
                               parameters: Mapping[str, float], include_paths: tuple[str, str, str],
                               output_directory: str) -> str:
    """Export only: preserve frozen D/G/S/B, stimuli, sizes, model and timing.

    AC has one separately counted supplemental DC OP within its process.
    Transient exports its native saved plot without linearize/interpolation.
    Real syntax/E2E testing is pending the numeric development budget.
    """
    values = canonical_parameters(parameters)
    config = task9_corner_config(base_config, CORNER_BY_ID[corner_id])
    directory = Path(output_directory)
    paths = {role: (directory / filename).as_posix() for role, filename in FILE_ROLES[kind].items()}
    if any(re.search(r"[\s\"'\n\r]", path) for path in paths.values()):
        raise ValueError("use a short ASCII output directory without whitespace or quotes")
    common = dict(config=config, parameters=values, invariant_path=include_paths[0],
                  nfet_corner_path=include_paths[1], pfet_corner_path=include_paths[2])
    spec = load_requirements()
    node_vectors = " ".join(f"v({node})" for node in NODES) + " i(VDD)"
    device_vectors = " ".join(model_columns(config))
    if kind == "op":
        old = generate_task7_op_netlist(**common, op_output_path=paths["data"], device_op_output_path=paths["device"])
        netlist = old
        rows = netlist.splitlines()
        rows = [f"wrdata {paths['data']} {node_vectors}" if line.startswith(f"wrdata {paths['data']} ")
                else f"wrdata {paths['device']} {device_vectors}" if line.startswith(f"wrdata {paths['device']} ")
                else line for line in rows]
        netlist = "\n".join(rows) + "\n"
    elif kind == "ac":
        old = generate_task7_ac_netlist(**common, ac_output_path=paths["data"],
            start_frequency_hz=spec["configuration"]["ac_start_hz"],
            stop_frequency_hz=spec["configuration"]["ac_stop_hz"],
            points_per_decade=spec["configuration"]["ac_points_per_decade"])
        exports = f"op\nwrdata {paths['bias_nodes']} {node_vectors}\nwrdata {paths['bias_device']} {device_vectors}\n"
        netlist = old.replace("ac dec ", exports + "ac dec ", 1)
    elif kind == "transient":
        old = generate_task7_transient_netlist(**common, transient_output_path=paths["data"])
        netlist = old.replace("quit\n", f"wrdata {paths['terminal_trace']} {node_vectors}\nquit\n", 1)
    else:
        raise ValueError("unsupported stage")
    netlist = netlist.replace("set wr_vecnames\n", "set wr_vecnames\nset numdgt=17\n", 1)
    if electrical_lines(old) != electrical_lines(netlist):
        raise RuntimeError("instrumentation changed electrical circuit")
    return netlist


def read_table(path: Path, expected_columns: list[str], *, expected_scale: str | None = None) -> list[list[float]]:
    if not path.is_file() or not path.stat().st_size:
        raise EvidenceProblem("missing_evidence", "required_physical_fields_present", f"missing/empty {path.name}")
    rows = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(rows) < 2 or rows[0][1:] != expected_columns or (expected_scale and rows[0][0] != expected_scale):
        raise EvidenceProblem("measurement_invalid", "required_physical_fields_present", f"wrong columns: {path.name}")
    if any(len(row) != len(expected_columns) + 1 for row in rows[1:]):
        raise EvidenceProblem("measurement_invalid", "required_physical_fields_present", f"wrong column count: {path.name}")
    return [[finite(value, path.name) for value in row] for row in rows[1:]]


def seal_stage(stage: dict[str, Any]) -> dict[str, Any]:
    """Bind derived values to an explicit, versioned measurement artifact."""
    content = json.dumps(measurement_payload(stage), sort_keys=True, allow_nan=False).encode()
    stage["artifacts"]["measurement"] = {"content": content, "sha256": sha256(content).hexdigest(), "run_id": stage["run_id"]}
    return stage


class StageAttemptError(EvidenceProblem):
    """Typed parser failure carrying the unscored, charged attempt and raw bytes."""

    def __init__(self, problem: EvidenceProblem, attempt: dict[str, Any]):
        super().__init__(problem.status, problem.rule, str(problem))
        self.attempt = attempt
        attempt["parser_failure"] = {"status": problem.status, "rule": problem.rule, "message": str(problem)}
        attempt["measurement_status"] = "unavailable" if not any(
            name in attempt["artifacts"] for name in FILE_ROLES[attempt["stage"]]) else "partial_invalid"
        issue = {"status": problem.status, "rule": problem.rule, "message": str(problem)}
        if problem.status != "simulation_error" and issue not in attempt["evidence_issues"]:
            attempt["evidence_issues"].append(issue)


def parse_stage_directory(directory: Path, *, kind: str, corner_id: str, parameters: Mapping[str, float],
                          base_config: Any, run_id: str, expected_file_hashes: Mapping[str, str],
                          process_status: str, returncode: int | None, process_seconds: float) -> dict[str, Any]:
    """Read-only parser. Caller supplies charged process status and run manifest.

    Unique run directories, no overwrite, and manifest registration before
    parsing are runner requirements. No prior output can be accepted by falling
    back to another path. File/manifest mismatches fail before metric use.
    """
    # Invalid charges are protocol errors, not missing data or simulator errors.
    process_seconds = seconds(process_seconds)
    stage = {"stage": kind, "corner_id": corner_id, "process_corner": CORNER_BY_ID[corner_id].process_corner,
        "identity": expected_identity(), "parameter_hash": digest(canonical_parameters(parameters)),
        "run_id": run_id, "parser_version": PARSER_VERSION, "process_status": process_status,
        "returncode": returncode, "process_calls": 1, "process_seconds": process_seconds,
        "metrics": {}, "statuses": {}, "nodes": {}, "devices": {}, "trace": {}, "artifacts": {},
        "evidence_issues": []}
    try:
        return _parse_directory(directory, stage, kind=kind, corner_id=corner_id, parameters=parameters,
            base_config=base_config, expected_file_hashes=expected_file_hashes,
            process_status=process_status, returncode=returncode)
    except EvidenceProblem as exc:
        raise StageAttemptError(exc, stage) from exc
    except (OSError, UnicodeError, ValueError, KeyError, IndexError) as exc:
        raise StageAttemptError(EvidenceProblem("measurement_invalid", "required_physical_fields_present",
            f"raw evidence parsing failed: {exc}"), stage) from exc


def _parse_directory(directory: Path, stage: dict[str, Any], *, kind: str, corner_id: str,
                     parameters: Mapping[str, float], base_config: Any,
                     expected_file_hashes: Mapping[str, str], process_status: str,
                     returncode: int | None) -> dict[str, Any]:
    spec = load_requirements()
    run_id = stage["run_id"]
    files = {"netlist": "circuit.cir", "log": "ngspice.log", **FILE_ROLES[kind]}
    for role, name in files.items():
        path = directory / name
        try:
            content = path.read_bytes() if path.is_file() else b""
            actual_hash = sha256(content).hexdigest()
            if path.is_file():
                stage["artifacts"][role] = {"content": content, "sha256": actual_hash, "run_id": run_id}
            if not content or name not in expected_file_hashes:
                stage["evidence_issues"].append({"status": "missing_evidence", "rule": "required_evidence_hashes_present",
                    "message": f"missing/empty required raw file/hash: {name}"})
            elif actual_hash != expected_file_hashes[name]:
                stage["evidence_issues"].append({"status": "measurement_invalid", "rule": "evidence_content_hashes_match",
                    "message": f"changed/stale {name}"})
        except OSError as exc:
            stage["evidence_issues"].append({"status": "missing_evidence", "rule": "required_evidence_hashes_present",
                "message": f"unreadable {name}: {exc}"})
    log = stage["artifacts"].get("log", {}).get("content", b"").decode("utf-8", errors="replace")
    # Structural audit is safe even for a failed process. Never infer physical
    # quantities, but retain damaged columns/nonfinite exports as extra issues.
    node_columns = [f"v({node})" for node in NODES] + ["i(VDD)"]
    formats = {"op": {"data": (node_columns, None), "device": (model_columns(base_config), None)},
        "ac": {"data": (["vdb(vout)", "180/pi*vp(vout)"], "frequency"),
               "bias_nodes": (node_columns, None), "bias_device": (model_columns(base_config), None)},
        "transient": {"data": (["v(command)", "v(vout)"], "time"), "terminal_trace": (node_columns, "time")}}
    for role, (columns, scale) in formats[kind].items():
        if stage["artifacts"].get(role, {}).get("content"):
            try:
                read_table(directory / FILE_ROLES[kind][role], columns, expected_scale=scale)
            except EvidenceProblem as exc:
                stage["evidence_issues"].append({"status": exc.status, "rule": exc.rule, "message": str(exc)})
            except (OSError, UnicodeError, ValueError) as exc:
                stage["evidence_issues"].append({"status": "measurement_invalid", "rule": "required_physical_fields_present", "message": str(exc)})
    if process_status != "success" or returncode != 0 or re.search(spec["simulation_error_conditions"]["log_error_regex"], log):
        raise EvidenceProblem("simulation_error", "simulator_process_and_entire_log", "process/log error")
    if stage["evidence_issues"]:
        issue = next((row for row in stage["evidence_issues"] if row["status"] == "missing_evidence"), stage["evidence_issues"][0])
        raise EvidenceProblem(issue["status"], issue["rule"], issue["message"])
    temperatures = re.findall(r"Doing analysis at TEMP\s*=\s*([-+0-9.eE]+)", log)
    if not temperatures:
        raise EvidenceProblem("missing_evidence", "temperature_applied_correctly", "TEMP absent")
    if any(abs(finite(value, "TEMP") - CORNER_BY_ID[corner_id].temperature_c) > spec["evaluation_validity_conditions"]["temperature_tolerance_c"] for value in temperatures):
        raise EvidenceProblem("measurement_invalid", "temperature_applied_correctly", "TEMP mismatch")
    stage["reported_temperature_c"] = float(temperatures[0])
    netlist = stage["artifacts"]["netlist"]["content"].decode()
    frozen = load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml")
    if base_config.to_dict() != frozen.circuit_config.to_dict() or task7_component_hashes(frozen) != TASK7_COMPONENT_HASHES:
        raise EvidenceProblem("measurement_invalid", "pdk_model_identity_valid", "frozen config/model identity differs")
    includes = tuple(re.findall(r'^\.include\s+"?([^"\n]+)"?\s*$', netlist, re.M))
    if len(includes) != 3:
        raise EvidenceProblem("measurement_invalid", "configuration_valid", "incorrect model includes")
    primitive = base_config.model.pdk_root / "libs.ref/sky130_fd_pr/spice"
    process = CORNER_BY_ID[corner_id].process_corner
    model_sources = [base_config.model.invariant_path,
        primitive / f"sky130_fd_pr__nfet_01v8__{process}.corner.spice",
        primitive / f"sky130_fd_pr__pfet_01v8__{process}.corner.spice"]
    for include, source in zip(includes, model_sources):
        actual = Path(include)
        if not actual.is_file() or actual.read_bytes() != source.read_bytes():
            raise EvidenceProblem("measurement_invalid", "pdk_model_identity_valid", "included model fragment differs")
        if source != model_sources[0]:
            pm3 = source.with_name(source.name.replace(".corner.spice", ".pm3.spice"))
            include_pm3 = actual.with_name(pm3.name)
            if not include_pm3.is_file() or include_pm3.read_bytes() != pm3.read_bytes():
                raise EvidenceProblem("measurement_invalid", "pdk_model_identity_valid", "included pm3 differs")
    expected = generate_candidate_netlist(kind, base_config=base_config, corner_id=corner_id,
        parameters=parameters, include_paths=includes, output_directory="output")
    if electrical_lines(expected) != electrical_lines(netlist):
        raise EvidenceProblem("measurement_invalid", "configuration_valid", "electrical circuit differs from frozen bench")
    def normalized_control(text: str) -> str:
        control = "\n".join(text.split(".control", 1)[1].splitlines())
        return re.sub(r"(?m)^wrdata\s+(\S+)\s+", lambda match: "wrdata " + Path(match[1]).name + " ", control).strip()
    if normalized_control(netlist) != normalized_control(expected):
        raise EvidenceProblem("measurement_invalid", "configuration_valid", "unapproved commands or output-grid transformation")
    if kind in ("op", "ac"):
        node_file = FILE_ROLES[kind]["data" if kind == "op" else "bias_nodes"]
        device_file = FILE_ROLES[kind]["device" if kind == "op" else "bias_device"]
        node_rows = read_table(directory / node_file, [f"v({node})" for node in NODES] + ["i(VDD)"])
        model_rows = read_table(directory / device_file, model_columns(base_config))
        if len(node_rows) != 1 or len(model_rows) != 1:
            raise EvidenceProblem("measurement_invalid", "op_available", "bias export must have one row")
        stage["nodes"] = dict(zip(NODES, node_rows[0][1:-1]))
        stage["applied_vdd_v"] = stage["nodes"]["vdd"]
        stage["devices"] = {role: dict(zip(MODEL_FIELDS, model_rows[0][1+i*len(MODEL_FIELDS):1+(i+1)*len(MODEL_FIELDS)]))
                            for i, role in enumerate(DEVICE_ROLES)}
        if kind == "op":
            stage["metrics"] = {"dc_power_w": abs(node_rows[0][-1]) * abs(stage["applied_vdd_v"]),
                                  "output_dc_voltage": stage["nodes"]["vout"]}
    if kind == "ac":
        rows = read_table(directory / "data.dat", ["vdb(vout)", "180/pi*vp(vout)"], expected_scale="frequency")
        cfg = spec["configuration"]
        count = round(log10(cfg["ac_stop_hz"] / cfg["ac_start_hz"]) * cfg["ac_points_per_decade"]) + 1
        if len(rows) != count or any(abs(row[0] / (cfg["ac_start_hz"] * 10 ** (i / cfg["ac_points_per_decade"])) - 1)
                > cfg["ac_frequency_relative_tolerance"] for i, row in enumerate(rows)):
            raise EvidenceProblem("measurement_invalid", "ac_measurement_valid", "incomplete/changed frozen frequency grid")
        stability = measure_task7_stability(parse_ac_output(directory / "data.dat"))
        stage["metrics"] = {"dc_gain_db": stability.dc_gain_db, "ugf_hz": stability.ugf_hz,
            "ugf_lower_bound_hz": stability.ugf_lower_bound_hz, "phase_margin_deg": stability.phase_margin_deg}
        stage["statuses"] = {"ugf_status": stability.ugf_status.value, "phase_margin_status": stability.phase_margin_status.value}
    if kind == "transient":
        data = read_table(directory / "data.dat", ["v(command)", "v(vout)"], expected_scale="time")
        trace = read_table(directory / "terminal_trace.dat", [f"v({node})" for node in NODES] + ["i(VDD)"], expected_scale="time")
        if len(data) != len(trace) or any(abs(a[0] - b[0]) > spec["configuration"]["transient_time_tolerance_s"]
                or abs(a[2] - b[1+NODES.index('vout')]) > spec["configuration"]["synchronized_trace_voltage_tolerance_v"]
                or abs(a[1] - b[1+NODES.index('vin_plus')]) > spec["configuration"]["synchronized_trace_voltage_tolerance_v"] for a, b in zip(data, trace)):
            raise EvidenceProblem("measurement_invalid", "transient_complete", "trace/measurement rows differ")
        stage["trace"] = {"grid": spec["configuration"]["transient_grid"], "time_s": [row[0] for row in trace],
            "nodes": [dict(zip(NODES, row[1:-1])) for row in trace]}
        stage["applied_vdd_v"] = trace[0][1+NODES.index("vdd")]
        slew = measure_task7_slew(parse_task7_transient(directory / "data.dat"), base_config)
        stage["metrics"] = {"positive_slew_v_per_s": slew.positive_slew_v_per_s, "negative_slew_v_per_s": slew.negative_slew_v_per_s}
        stage["statuses"] = {"positive_slew_status": slew.positive_status.value, "negative_slew_status": slew.negative_status.value}
    stage["measurement_status"] = "parsed"
    return seal_stage(stage)
