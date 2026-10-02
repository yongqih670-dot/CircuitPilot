"""Pure candidate-v3 evaluator: no simulator launch, no historical writes."""

from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Any, Mapping

from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER, CORNER_BY_ID
from circuitpilot.task9_9_accounting import AccountingAuthority, validate_records
from circuitpilot.task9_9_model_validity import (
    EvidenceProblem, bias_evidence, finite, transient_range_evidence,
)
from circuitpilot.task9_9_spec import (
    STAGES, VERSION, canonical_parameters, candidate_identity_hash, constraint_ids, digest,
    expected_identity, load_checklist, load_requirements, semantic_hashes,
)

STATUS_PRECEDENCE = ("simulation_error", "measurement_invalid", "model_invalid", "missing_evidence", "valid")
MEASUREMENT_FIELDS = ("metrics", "statuses", "nodes", "devices", "trace", "applied_vdd_v", "reported_temperature_c")


def measurement_payload(stage: Mapping[str, Any]) -> dict[str, Any]:
    return {key: stage.get(key) for key in MEASUREMENT_FIELDS}


def _bytes(content: str | bytes) -> bytes:
    return content.encode() if isinstance(content, str) else content


def _check_artifacts(stage: Mapping[str, Any], kind: str) -> None:
    spec = load_requirements()
    artifacts = stage.get("artifacts", {})
    for name in spec["evaluation_validity_conditions"]["required_artifact_roles"][kind]:
        artifact = artifacts.get(name)
        if not artifact or not artifact.get("content") or not artifact.get("sha256"):
            raise EvidenceProblem("missing_evidence", "required_evidence_hashes_present", f"missing/empty {name}")
        if artifact.get("run_id") != stage.get("run_id") or not stage.get("run_id"):
            raise EvidenceProblem("measurement_invalid", "fresh_output_provenance", f"stale output: {name}")
        content = _bytes(artifact["content"])
        if sha256(content).hexdigest() != artifact["sha256"]:
            raise EvidenceProblem("measurement_invalid", "evidence_content_hashes_match", f"hash mismatch: {name}")
    try:
        recorded = json.loads(_bytes(artifacts["measurement"]["content"]))
        if recorded != measurement_payload(stage):
            raise ValueError("parsed payload differs from sealed measurement")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise EvidenceProblem("measurement_invalid", "evidence_content_hashes_match", str(exc)) from exc


def evaluate_stage(stage: Mapping[str, Any], *, corner_id: str, kind: str,
                   parameter_hash: str) -> dict[str, Any]:
    """Validate one measured stage before allowing it to prove a hard failure."""
    spec = load_requirements()
    checks: dict[str, Any] = {}
    result: dict[str, Any] = {"stage": kind, "evaluation_status": "valid", "checks": checks,
                              "process_status": stage.get("process_status"),
                              "measurement_status": "valid", "constraints": {}, "diagnostics": {}, "errors": [],
                              "evidence_issues": list(stage.get("evidence_issues", []))}
    for name in spec["evaluation_validity_conditions"]["required_artifact_roles"][kind]:
        artifact = stage.get("artifacts", {}).get(name)
        if not artifact or not artifact.get("content") or not artifact.get("sha256"):
            result["evidence_issues"].append({"status": "missing_evidence", "rule": "required_evidence_hashes_present", "message": f"missing/empty {name}"})
        elif (sha256(_bytes(artifact["content"])).hexdigest() != artifact["sha256"]
                or artifact.get("run_id") != stage.get("run_id")):
            result["evidence_issues"].append({"status": "measurement_invalid", "rule": "evidence_content_hashes_match", "message": f"changed/stale {name}"})
    try:
        if stage.get("process_status") != "success" or stage.get("returncode") != 0:
            raise EvidenceProblem("simulation_error", "simulator_process_and_entire_log", "failed/timeout process")
        log = stage.get("artifacts", {}).get("log", {}).get("content", b"")
        log = _bytes(log).decode("utf-8", errors="replace")
        if re.search(spec["simulation_error_conditions"]["log_error_regex"], log):
            raise EvidenceProblem("simulation_error", "simulator_process_and_entire_log", "error in complete log")
        checks["simulator_process_and_entire_log"] = True
        if stage.get("parser_failure"):
            failure = stage["parser_failure"]
            raise EvidenceProblem(failure["status"], failure["rule"], failure["message"])
        if any(issue["status"] == "missing_evidence" for issue in result["evidence_issues"]):
            raise EvidenceProblem("missing_evidence", "required_evidence_hashes_present", "successful process lacks required evidence")
        _check_artifacts(stage, kind)
        for key in ("required_evidence_hashes_present", "evidence_content_hashes_match", "fresh_output_provenance"):
            checks[key] = True
        if stage.get("identity") != expected_identity():
            raise EvidenceProblem("measurement_invalid", "pdk_model_identity_valid", "stage identity mismatch")
        checks["pdk_model_identity_valid"] = True
        corner = CORNER_BY_ID[corner_id]
        if (stage.get("corner_id") != corner_id or stage.get("process_corner") != corner.process_corner
                or stage.get("stage") != kind or stage.get("parameter_hash") != parameter_hash):
            raise EvidenceProblem("measurement_invalid", "process_corner_identity_valid", "stage/corner/parameter mismatch")
        checks["process_corner_identity_valid"] = True
        limits = spec["evaluation_validity_conditions"]
        if abs(finite(stage.get("applied_vdd_v"), "applied_vdd_v") - corner.vdd_v) > limits["vdd_tolerance_v"]:
            raise EvidenceProblem("measurement_invalid", "vdd_applied_correctly", "incorrect applied VDD")
        checks["vdd_applied_correctly"] = True
        if abs(finite(stage.get("reported_temperature_c"), "reported_temperature_c") - corner.temperature_c) > limits["temperature_tolerance_c"]:
            raise EvidenceProblem("measurement_invalid", "temperature_applied_correctly", "incorrect applied TEMP")
        checks["temperature_applied_correctly"] = True
        if kind in ("op", "ac"):
            devices = bias_evidence(stage.get("nodes", {}), stage.get("devices", {}))
            result["diagnostics"]["devices"] = devices
            checks["model_coordinates_consistent"] = True
            checks["op_available" if kind == "op" else "ac_measurement_valid"] = True
            if abs(finite(stage["nodes"].get("vdd"), "vdd") - corner.vdd_v) > limits["vdd_tolerance_v"]:
                raise EvidenceProblem("measurement_invalid", "vdd_applied_correctly", "bias VDD differs")
            rule = "op_model_range_valid" if kind == "op" else "ac_bias_point_model_range_valid"
            if not all(row["range"]["model_range_valid"] for row in devices.values()):
                raise EvidenceProblem("model_invalid", rule, "bias outside documented model voltage domain")
            checks[rule] = True
        else:
            trace_result = transient_range_evidence(stage.get("trace", {}))
            result["diagnostics"]["transient"] = trace_result
            checks["transient_complete"] = True
            checks["transient_model_range_trace_available"] = True
            if any(abs(finite(row.get("vdd"), "trace.vdd") - corner.vdd_v) > limits["vdd_tolerance_v"] for row in stage["trace"]["nodes"]):
                raise EvidenceProblem("measurement_invalid", "vdd_applied_correctly", "trace VDD differs")
            if not trace_result["all_model_ranges_valid"]:
                raise EvidenceProblem("model_invalid", "transient_model_range_valid", "recorded sample outside model domain")
            checks["transient_model_range_valid"] = True
        metrics, statuses = stage.get("metrics", {}), stage.get("statuses", {})
        for name, rule in spec["functional_hard_constraints"].items():
            if rule["stage"] != kind:
                continue
            metric = rule["metric"]
            status_name = rule.get("required_status")
            if status_name:
                accepted = rule["accepted_status"]
                accepted = accepted if isinstance(accepted, list) else [accepted]
                if statuses.get(status_name) not in accepted:
                    raise EvidenceProblem("measurement_invalid", "ac_measurement_valid" if kind == "ac" else "transient_complete", f"unmeasured {name}")
                if statuses[status_name] == "right_censored":
                    metric = rule["censored_metric"]
            value = finite(metrics.get(metric), metric)
            delta = rule["threshold"] - value if rule["operator"] == "ge" else value - rule["threshold"]
            result["constraints"][name] = max(0.0, delta) / rule["normalization"]
        if kind == "op":
            requirement = spec["device_operating_hard_constraints"]
            for role, rules in requirement["role_rules"].items():
                values = result["diagnostics"]["devices"][role]["model"]
                values = {**values, "vds_plus_tolerance_minus_vdsat":
                    (values["vds"] + requirement["saturation_tolerance_v"]) - values["vdsat"]}
                for name in rules:
                    rule = requirement["rules"][name]
                    value = values[rule["metric"]]
                    passed = value > rule["threshold"] if rule["operator"] == "gt" else value >= rule["threshold"]
                    result["constraints"][f"{role}.{name}"] = float(not passed)
        checks["required_physical_fields_present"] = True
        if kind == "ac":
            checks["ac_measurement_valid"] = True
    except EvidenceProblem as exc:
        if exc.rule not in load_checklist()["checks"]:
            raise RuntimeError(f"unregistered rejection rule: {exc.rule}") from exc
        result["evaluation_status"] = exc.status
        result["measurement_status"] = stage.get("measurement_status") if stage.get("parser_failure") else "invalid"
        checks[exc.rule] = False
        result["errors"].append({"rule_id": exc.rule, "message": str(exc)})
        # Partial numeric observations remain diagnostics; no invalid stage
        # contributes a hard failure or an exact/lower-bound component.
        result["observed_unvalidated_constraints"] = result["constraints"]
        result["constraints"] = {}
    return result


def evaluate_candidate(bundle: Mapping[str, Any], *, accounting_authority: AccountingAuthority | None = None) -> dict[str, Any]:
    """Three orthogonal statuses; exact violation exists only for valid Full."""
    spec = load_requirements()
    result: dict[str, Any] = {"benchmark_version": VERSION, "candidate_benchmark_hash": candidate_identity_hash(), **semantic_hashes(),
        "evaluation_status": "valid", "coverage_status": "partial", "feasibility_status": "undetermined",
        "exact_robust_violation": None, "exact_constraint_violation_vector": None,
        "worst_corner_power_w": None, "corners": [], "candidate_errors": [],
        "data_tier": bundle.get("data_tier"), "development_sample": bundle.get("data_tier") == "development",
        "mode": bundle.get("mode"), "process_calls": 0, "accumulated_ngspice_seconds": 0.0}
    try:
        parameters = canonical_parameters(bundle.get("parameters", {}))
        result["parameter_hash"] = digest(parameters)
    except ValueError as exc:
        parameters = {}
        result["parameter_hash"] = None
        result["candidate_errors"].append({"rule_id": "parameter_domain_valid", "message": str(exc)})
    if bundle.get("identity") != expected_identity():
        result["candidate_errors"].append({"rule_id": "pdk_model_identity_valid", "message": "candidate identity mismatch"})
    if bundle.get("mode") not in spec["configuration"]["modes"]:
        result["candidate_errors"].append({"rule_id": "configuration_valid", "message": "unsupported mode"})
    if (bundle.get("data_tier") not in spec["configuration"]["data_tiers"]
            or bundle.get("source_kind") not in spec["configuration"]["source_kinds"]):
        result["candidate_errors"].append({"rule_id": "configuration_valid", "message": "unknown evidence tier/source"})
    incoming = bundle.get("corners", [])
    # Validate *all* charges before returning any physical/evaluation result.
    # Retries/failed superseded attempts remain separately billable, not scores.
    charge_records = [stage for row in incoming for stage in row.get("stages", {}).values()]
    charge_records.extend(bundle.get("additional_attempts", []))
    result["process_calls"], result["accumulated_ngspice_seconds"] = validate_records(
        charge_records, source_kind=bundle.get("source_kind"), parameter_hash=result["parameter_hash"],
        candidate_hash=result["candidate_benchmark_hash"], authority=accounting_authority)
    by_id = {row.get("corner_id"): row for row in incoming}
    if len(by_id) != len(incoming) or not set(by_id) <= set(CANONICAL_CORNER_ORDER):
        result["candidate_errors"].append({"rule_id": "process_corner_identity_valid", "message": "duplicate/unknown corner"})
    valid_values = {name: None for name in constraint_ids()}
    first_failure = None
    completed_stages = []
    attempted_stages = []
    passed_corners = []
    passed_stages = 0
    stage_statuses = []
    missing_stages = []
    evaluation_order = tuple(name for name in by_id if name in CANONICAL_CORNER_ORDER) + tuple(
        name for name in CANONICAL_CORNER_ORDER if name not in by_id)
    for corner_id in evaluation_order:
        row = by_id.get(corner_id, {})
        stages = row.get("stages", {})
        if not set(stages) <= set(STAGES):
            result["candidate_errors"].append({"rule_id": "configuration_valid", "message": "unknown stage"})
        corner_result = {"corner_id": corner_id, "stages": {}, "evaluation_status": "valid",
                         "coverage_status": "complete" if set(stages) == set(STAGES) else "partial",
                         "feasibility_status": "undetermined"}
        corner_failed = False
        for kind in STAGES:
            if kind not in stages:
                missing_stages.append({"corner_id": corner_id, "stage": kind})
                continue
            stage = stages[kind]
            measured = evaluate_stage(stage, corner_id=corner_id, kind=kind, parameter_hash=result["parameter_hash"])
            corner_result["stages"][kind] = measured
            stage_statuses.append(measured["evaluation_status"])
            attempted_stages.append({"corner_id": corner_id, "stage": kind})
            if measured["evaluation_status"] != "valid":
                continue
            completed_stages.append({"corner_id": corner_id, "stage": kind})
            failures = [name for name, value in measured["constraints"].items() if value > 0]
            if failures:
                corner_failed = True
                if first_failure is None:
                    first_failure = {"corner_id": corner_id, "stage": kind, "constraint": failures[0]}
            else:
                passed_stages += 1
            for name, value in measured["constraints"].items():
                old = valid_values[name]
                valid_values[name] = value if old is None else max(old, value)
        local_statuses = {x["evaluation_status"] for x in corner_result["stages"].values()}
        corner_result["evaluation_status"] = next((s for s in STATUS_PRECEDENCE if s in local_statuses), "valid")
        if corner_result["evaluation_status"] == "valid":
            if corner_failed:
                corner_result["feasibility_status"] = "measured_infeasible"
            elif corner_result["coverage_status"] == "complete":
                corner_result["feasibility_status"] = "feasible"
                passed_corners.append(corner_id)
        result["corners"].append(corner_result)
    result["corners"].sort(key=lambda row: CANONICAL_CORNER_ORDER.index(row["corner_id"]))
    complete = not missing_stages and len(by_id) == 15
    result["coverage_status"] = "complete" if complete else "budget_terminated" if bundle.get("termination_reason") == "budget" else "partial"
    if result["candidate_errors"]:
        result["evaluation_status"] = "measurement_invalid"
    else:
        result["evaluation_status"] = next((s for s in STATUS_PRECEDENCE if s in stage_statuses), "valid")
    if bundle.get("termination_reason") == "finished" and not complete and result["evaluation_status"] == "valid":
        result["evaluation_status"] = "missing_evidence"
        result["candidate_errors"].append({"rule_id": "full_15_corner_evidence_complete", "message": "claimed finish lacks full matrix"})
    if result["evaluation_status"] == "valid":
        result["feasibility_status"] = "measured_infeasible" if first_failure else "feasible" if complete else "undetermined"
    exact = (result["evaluation_status"] == "valid" and complete and bundle.get("mode") == "full")
    if exact:
        if any(value is None for value in valid_values.values()):
            raise RuntimeError("valid Full result has an unknown component")
        result["exact_constraint_violation_vector"] = dict(valid_values)
        result["exact_robust_violation"] = sum(valid_values.values())
        result["worst_corner_power_w"] = max(by_id[c]["stages"]["op"]["metrics"]["dc_power_w"] for c in CANONICAL_CORNER_ORDER)
    result["partial_feedback"] = {"version": spec["partial_feedback_semantics"]["version"],
        "measured_constraint_maxima": valid_values, "observed_violations": {k: v for k, v in valid_values.items() if v is not None and v > 0},
        "violation_lower_bound": sum(v for v in valid_values.values() if v is not None) if any(v is not None for v in valid_values.values()) else None,
        "passed_corners": passed_corners, "passed_stages": passed_stages, "completed_stages": completed_stages,
        "attempted_stages": attempted_stages,
        "first_proven_failure": first_failure, "unmeasured_corner_count": sum(not by_id.get(c, {}).get("stages") for c in CANONICAL_CORNER_ORDER),
        "unmeasured_analysis_count": 45 - len(completed_stages), "exact": False}
    result["meets_independent_witness_evidence_shape"] = (exact and result["feasibility_status"] == "feasible"
        and bundle.get("data_tier") == "future_witness_full" and bundle.get("source_kind") == "real_ngspice"
        and bundle.get("final_benchmark_hash") is not None and bundle.get("freeze_approval_id") is not None)
    result["witness_eligible"] = False
    result["witness_blocker"] = "implementation_candidate_is_not_a_final_approved_frozen_benchmark"
    # The candidate identity cannot self-promote into an experimental freeze.
    return result


def statistical_denominators(results: list[Mapping[str, Any]]) -> dict[str, Any]:
    counts = {"total_attempted_candidates": len(results)}
    for status in STATUS_PRECEDENCE:
        counts[f"{status}_candidates"] = sum(row["evaluation_status"] == status for row in results)
    for status in ("complete", "partial", "budget_terminated"):
        counts[f"{status}_candidates"] = sum(row["coverage_status"] == status for row in results)
    counts["feasible_candidates"] = sum(row["evaluation_status"] == "valid" and row["feasibility_status"] == "feasible" for row in results)
    counts["success_rate_denominator"] = "total_attempted_candidates"
    counts["success_rate"] = counts["feasible_candidates"] / len(results) if results else None
    counts["process_calls"] = sum(row["process_calls"] for row in results)
    counts["accumulated_ngspice_seconds"] = sum(row["accumulated_ngspice_seconds"] for row in results)
    return counts
