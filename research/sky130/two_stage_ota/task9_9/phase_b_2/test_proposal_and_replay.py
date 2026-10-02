"""B2 synthetic contract checks; never changes production behavior or starts SPICE."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import pytest

from audit_read_only import ROOT, ReadOnlyReceiptAuthority, decode, no_process_starts, read
from circuitpilot.task9_9_accounting import AccountingProtocolError
from circuitpilot.task9_9_evaluator import evaluate_stage
from circuitpilot.task9_9_evidence import seal_stage
from circuitpilot.task9_9_spec import candidate_identity_hash

HERE = Path(__file__).parent
B1 = HERE.parent / "phase_b"
PROPOSAL = read(HERE / "prospective_acceptance_protocol.json")
FACTS = read(HERE / "verified_facts.json")


@pytest.fixture(scope="session", autouse=True)
def no_real_process_guard(record_testsuite_property):
    record_testsuite_property("new_real_ngspice_starts", "0")
    record_testsuite_property("candidate_hash", candidate_identity_hash())
    record_testsuite_property("prospective_protocol_sha256", sha256((HERE / "prospective_acceptance_protocol.json").read_bytes()).hexdigest())
    record_testsuite_property("audit_script_sha256", sha256((HERE / "audit_read_only.py").read_bytes()).hexdigest())
    with no_process_starts() as blocked:
        yield
    assert blocked == []


def rule(mode, event):
    return next(r for r in PROPOSAL["mode_rules"] if r["mode"] == mode and r["event"] == event)


def stage(run_id):
    return decode(read(B1 / "runs" / run_id / "parsed_result.json"))


def evaluate(measured):
    return evaluate_stage(measured, corner_id=measured["corner_id"], kind=measured["stage"], parameter_hash=measured["parameter_hash"])


def test_permissions_and_historical_outcome_are_not_self_authorizing():
    assert PROPOSAL["status"] == "proposal_only"
    for key in ("new_simulation_authorized", "v3_adopted", "task10_authorized", "github_push_authorized", "production_implementation_changed", "physical_semantics_changed"):
        assert PROPOSAL[key] is False
    assert PROPOSAL["historical_B1_outcome_unchanged"] is True
    assert PROPOSAL["historical_B1"]["development_execution_status"] == "stopped"
    assert PROPOSAL["historical_B1"]["development_E2E_ready"] is False
    assert PROPOSAL["historical_B1"]["formal_validation_ready"] is False
    assert PROPOSAL["historical_B1"]["may_reopen_ledger"] is False
    assert PROPOSAL["historical_B1"]["may_use_remaining_budget_or_retry_reserves"] is False
    assert PROPOSAL["acceptance"]["future_session_status"] == "not_evaluated"


@pytest.mark.parametrize("mode,event", [(m, e) for m in ("development", "calibration", "search", "formal_validation") for e in "ABCDE"])
def test_every_mode_has_complete_stop_cost_and_denominator_contract(mode, event):
    row = rule(mode, event)
    assert {"analysis_action", "candidate_action", "experiment_action", "may_continue_other_prearranged_candidates",
            "denominator_handling", "cost_handling", "physical_feedback", "manual_review"} <= set(row)
    if event not in "BE":
        assert row["physical_feasibility"] == "undetermined"
    if event != "B":
        assert row["physical_feedback"].startswith("none")
        assert row["continues_current_candidate"] is False
    if event in "CDE":
        assert row["may_continue_other_prearranged_candidates"] is False
    if event == "E":
        assert row["does_not_overwrite_prior_stage_evaluation_status"] is True
        assert "evaluation_status" not in row


def test_model_rejection_can_only_continue_in_a_new_approved_prospective_session():
    gate = PROPOSAL["local_model_rejection_continuation_gate"]
    assert gate["requires_future_protocol_approval"] is True
    assert gate["requires_new_runtime_behavior_authorization_if_implemented"] is True
    assert gate["applies_to_existing_B1"] is False
    assert gate["missing_any"] == "stop_entire_session_for_review"
    assert len(gate["all_required"]) == 8
    assert PROPOSAL["counting"]["B1_midpoint_FF_preregistered_negative_control"] is False


def test_development_acceptance_does_not_demand_all_feasible_or_fabricated_controls():
    acceptance = PROPOSAL["acceptance"]
    assert acceptance["all_cases_must_be_model_valid"] is False
    assert acceptance["no_required_positive_negative_ratio"] is True
    assert acceptance["historical_outcome_may_be_relabelled"] is False
    assert "partial" in acceptance["if_no_valid_AC_or_transient_path"]
    assert rule("development", "B")["continues_current_candidate"] is True
    assert "hierarchical" in rule("search", "B")["note"]
    assert "full" in rule("search", "B")["note"]


def test_independent_data_budget_and_holdout_are_not_inherited():
    assert PROPOSAL["current_task_budget"] == {"new_real_processes": 0, "retries": 0, "may_inherit_previous_authorization": False}
    future = PROPOSAL["future_independent_calibration"]
    assert future["budget"]["authorized_processes"] == 0
    assert future["budget"]["requested_execution_processes"] is None
    assert future["data_isolation"]["development_reuse_for_validation"] is False
    assert future["data_isolation"]["physics_limits_may_be_fit"] is False
    assert PROPOSAL["retries"]["automatic"] == 0
    assert PROPOSAL["retries"]["old_B1_reserves_available"] is False


@pytest.mark.parametrize("process_status,returncode,log_error", [("timeout", None, False), ("failed", 1, False), ("success", 0, True)])
def test_synthetic_process_failure_remains_primary_despite_missing_exports(process_status, returncode, log_error):
    measured = stage(FACTS["attempts"][0]["run_id"])
    measured["process_status"], measured["returncode"] = process_status, returncode
    measured["artifacts"] = {"log": deepcopy(measured["artifacts"]["log"])}
    if log_error:
        measured["artifacts"]["log"]["content"] += b"\nPPerror: synthetic failed wrdata\n"
    result = evaluate(measured)
    assert result["evaluation_status"] == "simulation_error"
    assert result["constraints"] == {}
    assert any(i["status"] == "missing_evidence" for i in result["evidence_issues"])


def test_synthetic_success_without_export_is_not_physical_negative():
    measured = stage(FACTS["attempts"][0]["run_id"])
    del measured["artifacts"]["data"]
    result = evaluate(measured)
    assert result["evaluation_status"] == "missing_evidence"
    assert result["constraints"] == {}


def test_synthetic_pfet_coordinate_error_is_not_reliable_model_rejection():
    measured = stage(FACTS["attempts"][0]["run_id"])
    measured["devices"]["load_mirror"]["vgs"] *= -1
    seal_stage(measured)  # in-memory synthetic payload only, no raw file modification
    result = evaluate(measured)
    assert result["evaluation_status"] == "measurement_invalid"
    assert result["checks"]["model_coordinates_consistent"] is False
    assert result["constraints"] == {}


def test_actual_model_invalid_preserves_diagnostics_and_never_produces_violation():
    result = evaluate(stage(FACTS["attempts"][-1]["run_id"]))
    assert result["evaluation_status"] == "model_invalid"
    assert result["constraints"] == {}
    assert result["checks"]["model_coordinates_consistent"] is True
    assert result["checks"]["op_model_range_valid"] is False


def test_direct_raw_terminal_arithmetic_confirms_frozen_bound_failure():
    run_id = FACTS["attempts"][-1]["run_id"]
    lines = (B1 / "runs" / run_id / "op_nodes.dat").read_text().splitlines()
    values = [float(x) for x in lines[1].split()]
    vdd, vout = values[1], values[9]
    external_vds = vout - vdd
    assert external_vds == FACTS["stop_device"]["signed_v"]["vds"]
    assert external_vds < -1.95
    assert -1.95 - external_vds == FACTS["stop_device"]["vds_range"]["maximum_observed_excursion_v"]
    assert vout < vdd - 1.95  # 30 mV minimum drain level under this fixed support range


@pytest.mark.parametrize("corruption", ["negative_cost", "duplicate", "omission"])
def test_read_only_receipt_validation_cannot_mutate_or_reset_B1(corruption):
    db = B1 / "development_ledger.sqlite3"
    prior = sha256(db.read_bytes()).hexdigest()
    export = read(B1 / "ledger_export.json")
    rows = [r for r in export["attempts"] if r["design_id"] == "task9_7_development_best"]
    records = [{**r, "ledger_id": str(db.resolve())} for r in rows]
    authority = ReadOnlyReceiptAuthority(db, export["attempts"], export["binding"])
    if corruption == "negative_cost":
        records[0]["process_seconds"] = -1
    elif corruption == "duplicate":
        records[-1] = records[0]
    else:
        records.pop()
    with pytest.raises((RuntimeError, AccountingProtocolError)):
        authority.verify_records(records, rows[0]["parameter_hash"], candidate_identity_hash())
    assert sha256(db.read_bytes()).hexdigest() == prior


def test_version_probe_is_blocked_before_process_creation():
    with no_process_starts() as blocked:
        with pytest.raises(RuntimeError, match="B2 forbids"):
            subprocess.Popen(["ngspice", "--version"])
    assert blocked == ["blocked_process_start"]
