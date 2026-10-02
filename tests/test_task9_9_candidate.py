"""No-simulator semantic, error, ordering and candidate identity regressions."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
from math import nextafter, inf
from pathlib import Path
import subprocess

import numpy as np
import pytest

from circuitpilot.task9_5_benchmark import benchmark_v2_hash
from circuitpilot.task9_9_evaluator import evaluate_candidate, evaluate_stage, statistical_denominators
from circuitpilot.task9_9_evidence import read_table, seal_stage
from circuitpilot.task9_9_fitness import ExactFitnessComparator, PartialSearchComparator
from circuitpilot.task9_9_model_validity import EvidenceProblem, transient_range_evidence
from circuitpilot.task9_9_spec import constraint_ids, digest, load_requirements
from task9_9_fixtures import bundle, parameters, stage


@pytest.fixture(autouse=True)
def forbid_processes(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Task 9.9 Phase A tests must not launch processes")
    monkeypatch.setattr(subprocess, "Popen", forbidden)


@pytest.fixture(scope="module")
def full_result():
    return evaluate_candidate(bundle(full=True))


def evaluate_one(measured):
    return evaluate_stage(measured, corner_id=measured["corner_id"], kind=measured["stage"], parameter_hash=digest(parameters()))


def test_complete_synthetic_weak_inversion_pass_is_not_a_witness(full_result):
    assert (full_result["evaluation_status"], full_result["coverage_status"], full_result["feasibility_status"]) == ("valid", "complete", "feasible")
    assert full_result["exact_robust_violation"] == 0
    assert len(full_result["exact_constraint_violation_vector"]) == 43
    assert full_result["process_calls"] == 45
    assert full_result["witness_eligible"] is False
    for corner in full_result["corners"]:
        assert all(not row["diagnostics"]["vgs_gt_vth"] for row in corner["stages"]["op"]["diagnostics"]["devices"].values())


@pytest.mark.parametrize("name", list(load_requirements()["functional_hard_constraints"]))
def test_each_frozen_functional_threshold_has_exact_boundary(name):
    rule = load_requirements()["functional_hard_constraints"][name]
    measured = stage(rule["stage"])
    measured["metrics"][rule["metric"]] = rule["threshold"]
    seal_stage(measured)
    assert evaluate_one(measured)["constraints"][name] == 0
    measured["metrics"][rule["metric"]] = nextafter(rule["threshold"], -inf if rule["operator"] == "ge" else inf)
    seal_stage(measured)
    assert evaluate_one(measured)["constraints"][name] > 0


def test_valid_partial_hard_failure_is_proven_but_not_exact():
    evidence = bundle()
    measured = evidence["corners"][0]["stages"]["op"]
    measured["metrics"]["dc_power_w"] = .003
    seal_stage(measured)
    result = evaluate_candidate(evidence)
    assert (result["evaluation_status"], result["coverage_status"], result["feasibility_status"]) == ("valid", "partial", "measured_infeasible")
    assert result["exact_robust_violation"] is None
    assert result["partial_feedback"]["violation_lower_bound"] == 1
    assert result["partial_feedback"]["measured_constraint_maxima"]["gain_min"] is None
    assert result["partial_feedback"]["unmeasured_corner_count"] == 14


def test_budget_stop_without_failure_stays_undetermined():
    evidence = bundle()
    evidence["termination_reason"] = "budget"
    result = evaluate_candidate(evidence)
    assert (result["evaluation_status"], result["coverage_status"], result["feasibility_status"]) == ("valid", "budget_terminated", "undetermined")
    assert result["exact_robust_violation"] is None


def test_complete_valid_failure_has_exact_vector():
    evidence = bundle(full=True)
    measured = evidence["corners"][7]["stages"]["ac"]
    measured["metrics"]["dc_gain_db"] = 6
    seal_stage(measured)
    result = evaluate_candidate(evidence)
    assert result["coverage_status"] == "complete"
    assert result["feasibility_status"] == "measured_infeasible"
    assert result["exact_robust_violation"] == .5


@pytest.mark.parametrize("fault,expected", [
    ("model_range", "model_invalid"), ("coordinate", "measurement_invalid"),
    ("missing_id", "missing_evidence"), ("nonfinite", "measurement_invalid"),
    ("stale", "measurement_invalid"), ("hash", "measurement_invalid"),
    ("zero_exit_log_error", "simulation_error"), ("process_error", "simulation_error"),
    ("wrong_corner", "measurement_invalid"), ("wrong_temp", "measurement_invalid"),
    ("wrong_vdd", "measurement_invalid"), ("missing_hash", "missing_evidence"),
    ("missing_file", "missing_evidence"), ("identity", "measurement_invalid"),
])
def test_faults_never_become_physical_failures(fault, expected):
    measured = stage()
    if fault == "model_range":
        measured["nodes"]["tail_bias"] = 1.96
        measured["devices"]["tail"]["vgs"] = 1.96
    elif fault == "coordinate": measured["devices"]["load_mirror"]["vgs"] *= -1
    elif fault == "missing_id": del measured["devices"]["tail"]["id"]
    elif fault == "nonfinite": measured["metrics"]["dc_power_w"] = "nan"
    elif fault == "stale": measured["artifacts"]["data"]["run_id"] = "previous_run"
    elif fault == "hash": measured["artifacts"]["data"]["sha256"] = "0" * 64
    elif fault == "zero_exit_log_error":
        log = "PPerror: wrdata failed\nOperating point success\n"
        measured["artifacts"]["log"].update(content=log, sha256=sha256(log.encode()).hexdigest())
    elif fault == "process_error": measured["process_status"] = "timeout"
    elif fault == "wrong_corner": measured["process_corner"] = "ff"
    elif fault == "wrong_temp": measured["reported_temperature_c"] = 27.001
    elif fault == "wrong_vdd": measured["applied_vdd_v"] = 1.800001
    elif fault == "missing_hash": del measured["artifacts"]["data"]["sha256"]
    elif fault == "missing_file": measured["artifacts"]["data"]["content"] = ""
    elif fault == "identity": measured["identity"] = {}
    seal_stage(measured)
    evidence = bundle()
    evidence["corners"][0]["stages"]["op"] = measured
    result = evaluate_candidate(evidence)
    assert result["evaluation_status"] == expected
    assert result["feasibility_status"] == "undetermined"
    assert result["exact_robust_violation"] is None
    assert result["process_calls"] == 1
    assert result["accumulated_ngspice_seconds"] == .25


def test_vdsat_preserves_v2_expression_and_one_microvolt_tolerance():
    measured = stage()
    model = measured["devices"]["tail"]
    model["vdsat"] = model["vds"] + 1e-6
    seal_stage(measured)
    assert evaluate_one(measured)["constraints"]["tail.model_saturation"] == 0
    model["vdsat"] = nextafter(model["vdsat"], inf)
    seal_stage(measured)
    assert evaluate_one(measured)["constraints"]["tail.model_saturation"] == 1


@pytest.mark.parametrize("field,value,rule", [("gm", 0, "positive_gm"), ("gds", -1e-15, "nonnegative_gds"), ("vdsat", -1e-15, "nonnegative_vdsat")])
def test_retained_device_rules(field, value, rule):
    measured = stage()
    measured["devices"]["tail"][field] = value
    seal_stage(measured)
    assert evaluate_one(measured)["constraints"][f"tail.{rule}"] == 1


def test_trace_covers_all_interval_and_reports_excursion():
    measured = stage("transient")
    measured["trace"]["nodes"][5]["tail_bias"] = 1.96
    seal_stage(measured)
    result = evaluate_one(measured)
    assert result["evaluation_status"] == "model_invalid"
    axis = result["diagnostics"]["transient"]["devices"]["tail"]["axes"]["vgs"]
    assert axis["violation_sample_count"] == 1
    assert axis["first_observed_violation_time_s"] == 1e-8
    assert axis["maximum_observed_excursion_v"] == pytest.approx(.01)
    assert result["constraints"] == {}


@pytest.mark.parametrize("fault", ["missing", "incomplete", "grid", "gap", "nonfinite"])
def test_trace_omissions_and_invalid_sampling(fault):
    measured = stage("transient")
    if fault == "missing": measured["trace"] = {}
    elif fault == "incomplete": measured["trace"]["time_s"][-1] = 3.999e-6
    elif fault == "grid": measured["trace"]["grid"] = "interpolated"
    elif fault == "gap":
        del measured["trace"]["time_s"][3]
        del measured["trace"]["nodes"][3]
    else: measured["trace"]["nodes"][8]["tail"] = "nan"
    seal_stage(measured)
    assert evaluate_one(measured)["evaluation_status"] != "valid"


def test_transient_does_not_require_op_saturation():
    measured = stage("transient")
    for nodes in measured["trace"]["nodes"]: nodes["vout"] = .01
    seal_stage(measured)
    assert evaluate_one(measured)["evaluation_status"] == "valid"


def test_complete_hierarchy_has_no_exact_full_violation():
    result = evaluate_candidate(bundle(full=True, mode="hierarchical"))
    assert result["feasibility_status"] == "feasible"
    assert result["exact_robust_violation"] is None
    with pytest.raises(ValueError): ExactFitnessComparator().key(result)


def test_complete_model_invalid_is_undetermined_not_measured_infeasible():
    evidence = bundle(full=True)
    measured = evidence["corners"][0]["stages"]["op"]
    measured["nodes"]["tail_bias"] = 1.96
    measured["devices"]["tail"]["vgs"] = 1.96
    seal_stage(measured)
    result = evaluate_candidate(evidence)
    assert (result["evaluation_status"], result["coverage_status"], result["feasibility_status"]) == ("model_invalid", "complete", "undetermined")


def test_exact_comparator_regression_and_order_properties(full_result):
    comparator = ExactFitnessComparator()
    rng = np.random.default_rng(9901)
    examples = [deepcopy(full_result)]
    for _ in range(30):
        record = deepcopy(full_result)
        values = dict.fromkeys(constraint_ids(), 0.)
        values["gain_min"] = float(rng.uniform(1e-9, 5))
        record.update(exact_constraint_violation_vector=values, exact_robust_violation=sum(values.values()), feasibility_status="measured_infeasible")
        examples.append(record)
    assert all(comparator.compare(examples[0], row) < 0 for row in examples[1:])
    for _ in range(100):
        a, b, c = (examples[int(i)] for i in rng.integers(len(examples), size=3))
        assert comparator.compare(a,b) == -comparator.compare(b,a)
        if comparator.compare(a,b) <= 0 and comparator.compare(b,c) <= 0:
            assert comparator.compare(a,c) <= 0


def test_coverage_gives_no_intrinsic_precedence(full_result):
    complete = deepcopy(full_result)
    complete["feasibility_status"] = "measured_infeasible"
    complete["partial_feedback"]["violation_lower_bound"] = 1
    partial = evaluate_candidate(bundle())
    partial["feasibility_status"] = "measured_infeasible"
    partial["partial_feedback"]["violation_lower_bound"] = .1
    assert PartialSearchComparator().compare(partial, complete) < 0


def test_statistics_keep_invalid_attempts_and_costs(full_result):
    invalid = deepcopy(full_result)
    invalid.update(evaluation_status="simulation_error", feasibility_status="undetermined")
    counts = statistical_denominators([full_result, invalid])
    assert counts["total_attempted_candidates"] == 2
    assert counts["simulation_error_candidates"] == 1
    assert counts["success_rate"] == .5
    assert counts["process_calls"] == 90


@pytest.mark.parametrize("contents", ["", "scale wrong\n0 1\n", "scale v(a)\n0 nan\n", "scale v(a)\n0 1 2\n"])
def test_strict_table_parser(tmp_path, contents):
    path = tmp_path / "out.dat"
    path.write_text(contents)
    with pytest.raises(EvidenceProblem): read_table(path, ["v(a)"])


def test_parent_v2_hash_remains_frozen():
    assert benchmark_v2_hash() == load_requirements()["parent_v2_hash"]


def test_first_proven_failure_uses_actual_execution_order():
    evidence = bundle(mode="hierarchical")
    first = stage("op", "sf__nominal")
    first["metrics"]["dc_power_w"] = .003
    seal_stage(first)
    second = stage("op", "tt__nominal")
    second["metrics"]["dc_power_w"] = .003
    seal_stage(second)
    evidence["corners"] = [{"corner_id":"sf__nominal", "stages":{"op":first}},
                           {"corner_id":"tt__nominal", "stages":{"op":second}}]
    result = evaluate_candidate(evidence)
    assert result["partial_feedback"]["first_proven_failure"]["corner_id"] == "sf__nominal"
    assert result["corners"][0]["corner_id"] == "tt__nominal"


def test_candidate_cannot_self_approve_an_experimental_witness():
    from circuitpilot.task9_9_accounting import AccountingProtocolError
    evidence = bundle(full=True)
    evidence.update(source_kind="real_ngspice", data_tier="future_witness_full",
                    final_benchmark_hash="0"*64, freeze_approval_id="claimed_flag")
    with pytest.raises(AccountingProtocolError, match="persistent ledger"):
        evaluate_candidate(evidence)
    evidence["source_kind"] = "synthetic"
    result = evaluate_candidate(evidence)
    assert result["witness_eligible"] is False
    assert result["witness_blocker"] == "implementation_candidate_is_not_a_final_approved_frozen_benchmark"
