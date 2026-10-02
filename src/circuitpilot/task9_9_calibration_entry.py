"""Narrow preparation/parser adapter for a future independently authorized fixed suite.

No optimizer or formal-witness entry. Old DevelopmentRunner is not instantiated.
"""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re

from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER, CORNER_BY_ID
from circuitpilot.task9_9_calibration_fixtures import fixture_cases, render_fixture, check_connections, parse_fixture
from circuitpilot.task9_9_calibration_protocol import LOCAL_GATES, Policy, ProtocolError
from circuitpilot.task9_9_calibration_session import Item, json_safe
from circuitpilot.task9_9_development_runner import load_experiment_config_frozen, validate_real_model_inputs
from circuitpilot.task9_9_evidence import FILE_ROLES, StageAttemptError, generate_candidate_netlist, parse_stage_directory
from circuitpilot.task9_9_evaluator import evaluate_stage
from circuitpilot.task9_9_spec import canonical_parameters, digest, load_requirements
from circuitpilot.task9_9_calibration_resolution import resolve, key

VERSION = "task9_9_fixed_calibration_entry_v2"


def fixed_schedule(samples, *, session_id, purpose, final_benchmark_hash):
    if purpose not in {"ota_calibration", "ota_holdout"}: raise ProtocolError("unsupported OTA purpose")
    partition = "fresh_calibration" if purpose == "ota_calibration" else "sealed_holdout"
    result = []
    for sample in samples:
        params = canonical_parameters(sample["parameters"])
        if (sample.get("data_tier") != "future_validation" or sample.get("development_sample") is not False
                or sample.get("generated_after_freeze") is not True or sample.get("partition") != partition
                or sample.get("final_benchmark_hash") != final_benchmark_hash
                or sample.get("parameters_hash") != digest(params) or sample.get("parent_sample_id") is not None):
            raise ProtocolError("only independent post-freeze samples in the approved partition")
        for corner in CANONICAL_CORNER_ORDER:
            for kind in ("op", "ac", "transient"):
                result.append(Item(f"{session_id}:{sample['sample_id']}:full", sample["sample_id"], digest(params),
                                   corner, kind, purpose, Policy(purpose, "full", "ordinary_calibration", None, True)))
    return result


class MeasurementAdapter:
    def __init__(self, *, samples, includes_by_process, binding, systemic_clearances=None):
        self.samples = {row["sample_id"]: row for row in samples}
        self.fixtures = {row["id"]: row for row in fixture_cases()}
        self.includes = includes_by_process; self.binding = binding
        self.clearances = systemic_clearances or {}; self.prepared = {}
        self.config = load_experiment_config_frozen()

    def prepare(self, item, directory):
        process = CORNER_BY_ID[item.corner_id].process_corner
        includes = tuple(self.includes[process])
        validate_real_model_inputs(self.config, item.corner_id, includes)
        if item.policy.purpose == "fixture_calibration":
            case = self.fixtures[item.candidate_id]
            if digest(case) != item.parameter_hash or item.corner_id != case["corner_id"] or item.analysis != "op":
                raise ProtocolError("fixture identity mismatch")
            text = render_fixture(case, includes); check_connections(case, text, includes)
        else:
            sample = self.samples[item.candidate_id]
            if digest(canonical_parameters(sample["parameters"])) != item.parameter_hash:
                raise ProtocolError("sample identity mismatch")
            text = generate_candidate_netlist(item.analysis, base_config=self.config, corner_id=item.corner_id,
                    parameters=sample["parameters"], include_paths=includes, output_directory=".")
        with (directory / "circuit.cir").open("x", encoding="utf-8", newline="\n") as handle: handle.write(text)
        self.prepared[str(directory)] = sha256(text.encode()).hexdigest()

    def parse(self, item, directory, run_id, returncode):
        hashes = {p.name: sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}
        if hashes.get("circuit.cir") != self.prepared.get(str(directory)):
            return {"event": "integrity_error", "raw_file_hashes": hashes}
        if item.policy.purpose == "fixture_calibration":
            case = self.fixtures[item.candidate_id]
            result = parse_fixture(case, directory, expected_hashes=hashes, returncode=returncode)
            log = (directory / "ngspice.log").read_text(errors="replace") if (directory / "ngspice.log").is_file() else ""
            temperatures = re.findall(r"Doing analysis at TEMP\s*=\s*([-+0-9.eE]+)", log)
            if result["event"] not in {"simulation_error", "missing_evidence", "integrity_error"}:
                if not temperatures: result = {"event": "missing_evidence"}
                elif any(abs(float(t)-CORNER_BY_ID[item.corner_id].temperature_c) > 1e-9 for t in temperatures):
                    result = {"event": "coordinate_error"}
            known_negative = result["event"] == "model_invalid" and case["reverse"] and case["expected_event"] == "model_invalid"
            result["local_gates"] = dict.fromkeys(LOCAL_GATES, known_negative)
        else:
            sample = self.samples[item.candidate_id]
            try:
                stage = parse_stage_directory(directory, kind=item.analysis, corner_id=item.corner_id,
                        parameters=sample["parameters"], base_config=self.config, run_id=run_id,
                        expected_file_hashes=hashes, process_status="success" if returncode == 0 else "exit_error",
                        returncode=returncode, process_seconds=0.)  # replaced ONLY by the ledger-owned actual receipt
            except StageAttemptError as exc: stage = exc.attempt
            evaluated = evaluate_stage(stage, corner_id=item.corner_id, kind=item.analysis, parameter_hash=item.parameter_hash)
            status = evaluated["evaluation_status"]
            event = "valid_hard_fail" if status == "valid" and any(v > 0 for v in evaluated["constraints"].values()) else "valid_pass" if status == "valid" else "parse_error" if status == "measurement_invalid" else status
            result = {"event": event, "parsed_stage": stage, "stage_evaluation": evaluated}
            # A new unexplained common failure pattern cannot be cleared by a parser.
            # User/manual clearance is separately bound to this exact run and evidence.
            clearance = self.clearances.get(run_id, {})
            cleared = (clearance.get("status") == "approved" and clearance.get("binding") == self.binding
                       and clearance.get("run_id") == run_id and clearance.get("evidence_hash") == digest(hashes)
                       and clearance.get("systemic_assessment") == "candidate_local_only"
                       and bool(clearance.get("approval_record_id")))
            checks = evaluated["checks"]
            result["local_gates"] = {"terminated": returncode == 0,
                "fresh_complete_artifacts": all(checks.get(k) is True for k in ("required_evidence_hashes_present", "evidence_content_hashes_match", "fresh_output_provenance")),
                "identity_verified": all(checks.get(k) is True for k in ("pdk_model_identity_valid", "process_corner_identity_valid", "vdd_applied_correctly", "temperature_applied_correctly")),
                "coordinates_verified": checks.get("model_coordinates_consistent") is True or checks.get("transient_complete") is True,
                "finite_vectors": status == "model_invalid", "signed_domain_replayed": status == "model_invalid",
                "costs_verified": False, "budget_available": False, "remaining_cases_preregistered": False,
                "systemic_clearance_bound": cleared}
        result["raw_file_hashes"] = hashes
        with (directory / "measurement.json").open("x", encoding="utf-8") as handle:
            json.dump(json_safe(result), handle, sort_keys=True, indent=2, allow_nan=False)
        return result


def coverage(results, items, links):
    """Engineering coverage only. Not a feasible fraction or a witness certificate."""
    planned_keys = {key(asdict(i)) for i in items}
    results = [r for r in results if key(r["item"]) in planned_keys]
    links = [r for r in links if key(r["item"]) in planned_keys]
    selection = resolve(results, links)
    results, links = selection["measurements"], selection["links"]
    valid = {(r["item"]["corner_id"], r["item"]["analysis"]) for r in results
             if r["measurement"]["event"] in {"valid_pass", "valid_hard_fail"}}
    by_evaluation = {}
    for r in results: by_evaluation.setdefault(r["item"]["evaluation_id"], []).append(r)
    complete_valid = [key for key, rows in by_evaluation.items() if len(rows) == 45 and
                      all(r["measurement"]["event"] in {"valid_pass", "valid_hard_fail"} for r in rows)]
    required = {(c, a) for c in CANONICAL_CORNER_ORDER for a in ("op", "ac", "transient")}
    blocked = any(r["action"]["session"] != "continue" for r in results)
    accounted = ({key(r["item"]) for r in results+links} == {key(asdict(i)) for i in items})
    enough = valid == required and bool(complete_valid) and not blocked and accounted
    return {"engineering_coverage_status": "sufficient" if enough else "insufficient",
            "complete_model_valid_full_evaluations": complete_valid, "valid_corner_analysis_cells": len(valid),
            "required_cells": 45, "all_planned_steps_accounted": accounted,
            "attempt_count": selection["attempt_count"], "resolved_analysis_count": len(results),
            "recovered_attempt_ids": selection["recovered_attempt_ids"], "resolution_version": selection["version"],
            "OTA_positive_ratio_required": False, "formal_validation_ready": False,
            "task10_authorized": False, "exact_violation_created_by_adapter": False}


def evaluation_closeout(results, items, links):
    """Separate purpose acceptance from physical/evaluation/coverage states; no exact fill."""
    selection = resolve(results, links)
    results, links = selection["measurements"], selection["links"]
    closeouts = []
    for evaluation_id in dict.fromkeys(i.evaluation_id for i in items):
        planned = [i for i in items if i.evaluation_id == evaluation_id]
        measured = [r for r in results if r["item"]["evaluation_id"] == evaluation_id]
        skips = [l for l in links if l["item"]["evaluation_id"] == evaluation_id]
        policy = planned[0].policy
        events = [r["measurement"]["event"] for r in measured]
        valid = bool(measured) and all(e in {"valid_pass", "valid_hard_fail"} for e in events)
        expected_cells = {(c,a) for c in CANONICAL_CORNER_ORDER for a in ("op", "ac", "transient")}
        cells = {(r["item"]["corner_id"], r["item"]["analysis"]) for r in measured}
        complete = valid and not skips and (len(measured) == len(planned) if policy.purpose == "fixture_calibration"
                                             else len(measured) == 45 and cells == expected_cells)
        physical = "undetermined"
        if valid and policy.purpose != "fixture_calibration":
            physical = "measured_infeasible" if "valid_hard_fail" in events else "feasible" if complete else "undetermined"
        acceptance = "pending"
        model_rejected = any(r["measurement"]["event"] == "model_invalid" and r["action"]["session"] == "continue" for r in measured)
        if policy.target_type == "ordinary_calibration": acceptance = "valid_measurement" if complete else "model_rejected" if model_rejected else "partial_or_blocked"
        elif policy.target_type == "negative_control": acceptance = "check_pass" if measured and measured[0]["action"]["acceptance"] == "check_pass" else "check_fail_or_unrun"
        elif policy.target_type == "measurement_control": acceptance = "check_pass" if complete else "check_fail_or_unrun"
        elif policy.target_type == "required_positive": acceptance = "check_pass" if complete and all(e == "valid_pass" for e in events) else "check_fail_or_unrun"
        invalid_event = next((e for e in events if e not in {"valid_pass", "valid_hard_fail"}), None)
        closeouts.append({"evaluation_id": evaluation_id, "candidate_id": planned[0].candidate_id,
            "purpose": policy.purpose, "evaluation_mode": policy.evaluation_mode, "target_type": policy.target_type,
            "entered": bool(measured), "evaluation_status": invalid_event or "valid" if measured else "not_run",
            "coverage_status": "complete" if complete else "partial", "physical_feasibility": physical,
            "target_acceptance": acceptance, "exact_robust_violation": None,
            "benchmark_complete_requires_external_pinned_evaluator": True,
            "linked_not_run_count": len(skips), "independent_witness": False})
    return closeouts
