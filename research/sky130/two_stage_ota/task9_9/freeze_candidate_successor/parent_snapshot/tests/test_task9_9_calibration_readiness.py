"""Synthetic-only prospective control flow. None of these are independent samples."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import pytest

from circuitpilot.task7_protocol import SEARCH_DIMENSIONS, decode_unit_candidate
from circuitpilot.task9_9_calibration_protocol import LOCAL_GATES, Policy, ProtocolError, decide, contract
from circuitpilot.task9_9_calibration_session import Item, Ledger, RealBackend, Session, analysis_charge, host_identity
from circuitpilot.task9_9_calibration_entry import fixed_schedule, coverage, evaluation_closeout
from circuitpilot.task9_9_calibration_fixtures import fixture_cases, render_fixture, check_connections, layout, check_fixture_values, parse_fixture, vectors
from circuitpilot.task9_9_calibration_sampling import VERSION as SAMPLING_VERSION, generate_partition
from circuitpilot.task9_9_spec import digest


@pytest.fixture(scope="session", autouse=True)
def bind_new_source_tests(record_testsuite_property):
    sources = sorted(Path("src/circuitpilot").glob("task9_9_calibration_*.py"))
    def inventory(): return {str(p): sha256(p.read_bytes()).hexdigest() for p in sources}
    before = inventory()
    record_testsuite_property("new_adapter_source_inventory", digest(before))
    record_testsuite_property("real_ngspice_new_starts", "0")
    record_testsuite_property("test_evidence_tier", "synthetic_mock_not_independent_calibration")
    yield
    assert inventory() == before


class Clock:
    def __init__(self): self.value = 100.
    def __call__(self): return self.value


class Process:
    pid = 999
    def __init__(self, clock, behavior="ok"): self.clock, self.behavior, self.actions = clock, behavior, []
    def wait(self, timeout):
        self.clock.value += .5
        if timeout == 30 and self.behavior == "interrupt": raise KeyboardInterrupt("synthetic interruption")
        if timeout == 30 and self.behavior == "timeout": raise subprocess.TimeoutExpired("mock", timeout)
        if self.behavior == "unkillable": raise subprocess.TimeoutExpired("mock", timeout)
        return 7 if self.behavior == "exit_error" else 0
    def terminate(self): self.actions.append("terminate")
    def kill(self): self.actions.append("kill")


class ConfirmedHostIO(OSError):
    confirmed_not_started = True
    temporary_host_io = True


class Backend:
    source_kind = "synthetic_mock"
    def __init__(self, clock, behavior="ok"): self.clock, self.behavior, self.processes = clock, behavior, []
    def start(self, directory):
        if self.behavior == "host_io": raise ConfirmedHostIO("synthetic known-unstarted host I/O")
        if self.behavior == "unknown_start": raise OSError("unknown whether launched")
        process = Process(self.clock, self.behavior); self.processes.append(process)
        return process


def budget(main=200, retry=3, seconds_cap=10000, wall=10000):
    group = {"main_processes": main, "retry_processes": retry, "op": main+retry, "ac": main+retry,
             "transient": main+retry, "simulator_seconds": seconds_cap, "wall_seconds": wall,
             "retry_analyses": ["op", "ac", "transient"]}
    return {**group, "timeout_seconds": 30, "automatic_retries": 0, "cohorts": {"ota_calibration": dict(group)}}


def build_mock(tmp_path, *, behavior="ok", events=None, mode="full", local=True, limits=None, verify=lambda: True):
    clock = Clock()
    binding = {"implementation_candidate_hash": "synthetic", "final_benchmark_hash": None,
               "engine_candidate_hash": "synthetic_engine", "plan_hash": "synthetic_plan",
               "ledger_path": str((tmp_path/"ledger.sqlite3").resolve()), "output_root": str((tmp_path/"runs").resolve())}
    auth = {"status": "approved", "binding": binding, "synthetic_test_authorized": True,
            "allow_local_model_rejection": local, "real_simulation_authorized": False}
    ledger = Ledger(tmp_path/"ledger.sqlite3", tmp_path/"runs", binding=binding, auth=auth,
                    budget=limits or budget(), wall_clock=clock)
    backend = Backend(clock, behavior)
    events = events or {}
    def parse(item, directory, run_id, returncode):
        event = events.get((item.candidate_id, item.analysis), "valid_pass")
        if isinstance(event, BaseException): raise event
        return {"event": event, "local_gates": dict.fromkeys(LOCAL_GATES, True), "data_tier": "synthetic_mock"}
    session = Session(ledger, backend, prepare=lambda i, d: None, parse=parse, verify_identity=verify, monotonic=clock)
    policy = Policy("ota_calibration", mode, "ordinary_calibration", None, True)
    items = [Item(f"eval:{design}", design, f"params:{design}", "tt__nominal", kind, "ota_calibration", policy)
             for design in ("synthetic_a", "synthetic_b") for kind in ("op", "ac", "transient")]
    return session, items, clock


@pytest.mark.parametrize("mode,expected", [("full", 6), ("hierarchical", 4)])
def test_hard_failure_real_control_flow(tmp_path, mode, expected):
    session, items, _ = build_mock(tmp_path, mode=mode, events={("synthetic_a", "op"): "valid_hard_fail"})
    output = session.run(items)
    assert len(output["results"]) == expected
    assert all(r["item"]["policy"]["evaluation_mode"] == mode for r in output["results"])
    if mode == "hierarchical":
        assert len(output["skips"]) == 2
        assert all(r["parent_run_id"] == output["results"][0]["run_id"] for r in output["skips"])
    assert output["accounting"]["entered_evaluations"] == 2


@pytest.mark.parametrize("authorized,expected", [(True, 4), (False, 1)])
def test_model_rejection_skip_and_next_candidate(tmp_path, authorized, expected):
    session, items, _ = build_mock(tmp_path, local=authorized, events={("synthetic_a", "op"): "model_invalid"})
    output = session.run(items)
    assert len(output["results"]) == expected
    assert output["results"][0]["action"]["physical_feedback"] is False
    assert output["skips"][0]["reason"] == ("model_invalid" if authorized else "global_stop")
    assert all(r["process_calls"] == 0 for r in output["skips"])


@pytest.mark.parametrize("event", ["missing_evidence", "parse_error", "coordinate_error", "identity_error",
                        "integrity_error", "accounting_error", "cost_unknown", "budget_exhausted", "simulation_error", "timeout"])
def test_anomalies_global_not_local_continue(tmp_path, event):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): event})
    output = session.run(items)
    assert len(output["results"]) == 1 and len(output["skips"]) == 5
    assert output["accounting"]["entered_evaluations"] == 1
    assert output["accounting"]["confirmed_process_calls"] == 1
    assert output["results"][0]["action"]["physical_feedback"] is False
    with pytest.raises(ProtocolError): session.execute(items[3])


@pytest.mark.parametrize("missing_gate", LOCAL_GATES)
def test_every_missing_local_gate_fails_closed(missing_gate):
    gates = dict.fromkeys(LOCAL_GATES, True); gates[missing_gate] = None
    assert decide(Policy("ota_calibration", "full", "ordinary_calibration", None, True), "model_invalid", gates).session == "halt"


@pytest.mark.parametrize("target,event,accept", [("required_positive", "valid_hard_fail", "check_fail"),
                          ("required_positive", "model_invalid", "check_fail"),
                          ("negative_control", "model_invalid", "check_pass"),
                          ("negative_control", "valid_pass", "check_fail"),
                          ("measurement_control", "model_invalid", "check_fail")])
def test_target_acceptance_distinct(target, event, accept):
    expected = "model_invalid" if target == "negative_control" else "valid_pass" if target == "measurement_control" else None
    policy = Policy("fixture_calibration", "full", target, expected, True)
    assert decide(policy, event, dict.fromkeys(LOCAL_GATES, True)).acceptance == accept


def test_contract_rows_are_executable():
    for row in contract()["rows"]:
        target = row["target_type"]
        expected = "model_invalid" if target == "negative_control" else "valid_pass" if target == "measurement_control" else None
        policy = Policy(row["purpose"], row["evaluation_mode"], target, expected, True)
        action = decide(policy, row["event"], dict.fromkeys(LOCAL_GATES, row["local_authorization_and_all_gates"]))
        assert all(row[key] == value for key, value in asdict(action).items())


@pytest.mark.parametrize("behavior,calls,known", [("interrupt", 1, True), ("timeout", 1, True),
                           ("unkillable", 1, False), ("host_io", 0, True), ("unknown_start", 0, False)])
def test_cleanup_and_unresolved_recovery(tmp_path, behavior, calls, known):
    session, items, _ = build_mock(tmp_path, behavior=behavior)
    with pytest.raises(BaseException): session.run(items)
    summary = session.ledger.summary()
    assert summary["confirmed_process_calls"] == calls and summary["budget_verified"] is known
    assert summary["entered_evaluations"] == 1 and summary["attempts"] == 1
    if not known: assert summary["total_seconds"] is None and summary["unresolved_run_ids"]
    if behavior == "interrupt": assert summary["total_seconds"] == 1.0
    # Reopening preserves both wall start and reservation, never creates a fresh account.
    reopened = Ledger(session.ledger.path, session.ledger.root, binding=session.ledger.binding,
                      auth=session.ledger.auth, budget=session.ledger.budget, wall_clock=session.ledger.wall_clock)
    assert reopened.summary() == summary
    with pytest.raises(ProtocolError): reopened.reserve(items[0])


def test_pid_write_failure_cleanup_does_not_depend_on_ledger(tmp_path, monkeypatch):
    session, items, _ = build_mock(tmp_path)
    monkeypatch.setattr(session.ledger, "started", lambda *a: (_ for _ in ()).throw(OSError("PID write failed")))
    with pytest.raises(OSError): session.execute(items[0])
    assert session.backend.processes[0].actions == ["terminate"]
    assert session.ledger.summary()["confirmed_process_calls"] == 1
    assert session.ledger.summary()["total_seconds"] == .5


def test_specific_host_io_retry_billed_and_denominator_not_increased(tmp_path):
    session, items, _ = build_mock(tmp_path, behavior="host_io")
    with pytest.raises(ConfirmedHostIO): session.execute(items[0])
    parent = session.ledger.rows()[0]["run_id"]
    with pytest.raises(ProtocolError): session.ledger.reserve(items[0], retry_of=parent)
    approval = {"status": "approved", "binding": session.ledger.binding, "retry_of": parent,
                "classification": "confirmed_temporary_host_io", "approval_record_id": "synthetic_specific_retry",
                "evidence_hash": "synthetic_archive_hash"}
    session.backend.behavior = "ok"
    result = session.execute(items[0], retry_of=parent, retry_approval=approval)
    assert result["run_id"] != parent
    summary = session.ledger.summary()
    assert (summary["entered_evaluations"], summary["attempts"], summary["confirmed_process_calls"], summary["retry_attempts"]) == (1, 2, 1, 1)
    with pytest.raises(ProtocolError): session.ledger.reserve(items[0], retry_of=parent, retry_approval=approval)


@pytest.mark.parametrize("limit", ["main_processes", "op", "ac", "transient", "simulator_seconds", "wall_seconds"])
def test_all_budget_dimensions(tmp_path, limit):
    limits = budget()
    if limit in {"main_processes", "op", "ac", "transient"}: limits[limit] = 0
    elif limit == "simulator_seconds": limits[limit] = 29
    session, items, clock = build_mock(tmp_path, limits=limits)
    if limit == "wall_seconds": clock.value += limits[limit]
    index = 1 if limit == "ac" else 2 if limit == "transient" else 0
    with pytest.raises(ProtocolError): session.execute(items[index])
    assert not session.backend.processes


def test_identity_gate_and_accounting_tamper(tmp_path):
    session, items, _ = build_mock(tmp_path)
    session.execute(items[0])
    receipt = session.ledger.rows()[0]
    changed = dict(receipt, process_seconds=-5)
    session.ledger.db.execute("UPDATE attempts SET payload=? WHERE run_id=?", (json.dumps(changed), receipt["run_id"]))
    with pytest.raises(ProtocolError): session.execute(items[1])
    assert len(session.backend.processes) == 1


def test_identity_failure_is_prestart(tmp_path):
    session, items, _ = build_mock(tmp_path, verify=lambda: False)
    with pytest.raises(ProtocolError): session.execute(items[0])
    assert session.ledger.summary()["attempts"] == 0


def test_partial_full_never_exact_and_coverage_all_rejected_not_success(tmp_path):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): "model_invalid", ("synthetic_b", "op"): "model_invalid"})
    output = session.run(items)
    report = coverage(output["results"], items, output["skips"])
    assert report["engineering_coverage_status"] == "insufficient"
    assert not report["exact_violation_created_by_adapter"]


def test_ac_extra_op_and_main_math():
    assert analysis_charge("op") == {"op": 1, "ac": 0, "transient": 0}
    assert analysis_charge("ac") == {"op": 1, "ac": 1, "transient": 0}
    main = ["op"]*18 + [kind for _ in range(12*15) for kind in ("op", "ac", "transient")]
    assert len(main) == 558
    assert {k: sum(analysis_charge(a)[k] for a in main) for k in ("op", "ac", "transient")} == {"op": 378, "ac": 180, "transient": 180}


def test_real_backend_unapproved_blocks_before_popen_or_version(monkeypatch):
    launches = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: launches.append(a))
    for auth in ({}, {"status": "approved", "binding": {}, "real_simulation_authorized": False},
                 {"status": "approved", "binding": {}, "real_simulation_authorized": True, "final_definition_approved": True}):
        with pytest.raises(ProtocolError): RealBackend(Path("never_read_ngspice.exe"), "x", auth, {})
    assert launches == []


def test_no_auth_ledger_has_no_side_effects(tmp_path):
    with pytest.raises(ProtocolError): Ledger(tmp_path/"ledger", tmp_path/"runs", binding={}, auth={}, budget={})
    assert not list(tmp_path.iterdir())


def test_unapproved_sampler_never_called():
    def forbidden(**kwargs): pytest.fail("actual sample generator called")
    with pytest.raises(ProtocolError):
        generate_partition("fresh_calibration", approval={}, final_benchmark_hash=None,
                           forbidden_parameters=[], sampler_factory=forbidden)


def test_fake_sampler_mapping_only_not_actual_calibration():
    class FakeSampler:
        def __init__(self, **kw): assert kw["seed"] == 9909002 and kw["scramble"] is True
        def random_base2(self, exponent):
            assert exponent == 2
            return [[.1+.2*i]*12 for i in range(4)]
    approval = {"status": "approved", "generation_authorized": True, "final_benchmark_hash": "a"*64,
                "protocol_version": SAMPLING_VERSION, "freeze_record_hash": "synthetic_freeze", "forbidden_registry_complete": True}
    rows = generate_partition("sealed_holdout", approval=approval, final_benchmark_hash="a"*64,
                              forbidden_parameters=[], sampler_factory=FakeSampler)
    assert len(rows) == 4 and rows[0]["parameters"] == decode_unit_candidate([.1]*12)
    with pytest.raises(ProtocolError):
        generate_partition("sealed_holdout", approval=approval, final_benchmark_hash="a"*64,
                           forbidden_parameters=[rows[0]["parameters"]], sampler_factory=FakeSampler)
    # These parameters are synthetic fixture vectors only, never archived as future samples.


@pytest.mark.parametrize("case", fixture_cases(), ids=lambda case: case["id"])
def test_registered_fixture_wiring(case):
    paths = ("models/invariant.spice", "models/nfet.corner.spice", "models/pfet.corner.spice")
    netlist = render_fixture(case, paths)
    assert check_connections(case, netlist, paths)
    assert "__" not in netlist.replace("sky130_fd_pr__", "")
    assert len(layout(case)[2]) in (1, 2, 3)  # never seven OTA roles
    with pytest.raises(ProtocolError): check_connections(case, netlist.replace(" DC ", " DC 0 ", 1), paths)


def test_reverse_single_is_expected_model_invalid_not_physical_negative():
    case = fixture_cases()[1]
    model = [1e-5, .9, .1, .5, .2, 1e-4, 1e-6]
    result = check_fixture_values(case, [-.1, .9, 0, 0, 1.8], model)
    assert result["event"] == "model_invalid" and result["physical_ota_constraints"] is None
    assert result["diagnostics"][0]["internal_coordinate_check"] == "not_applicable_reverse_control"


def test_evaluation_mode_identity_cannot_mix(tmp_path):
    session, items, _ = build_mock(tmp_path)
    items[1] = replace(items[1], policy=replace(items[1].policy, evaluation_mode="hierarchical"))
    with pytest.raises(ProtocolError): session.run(items)
    assert not session.backend.processes
    assert session.ledger.summary()["session_state"] == "halt"


def test_full_matrix_valid_negative_can_supply_engineering_coverage(tmp_path):
    from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): "valid_hard_fail"})
    items = [replace(items[0], corner_id=c, analysis=a) for c in CANONICAL_CORNER_ORDER for a in ("op", "ac", "transient")]
    output = session.run(items)
    assert len(output["results"]) == 45
    report = coverage(output["results"], items, output["skips"])
    assert report["engineering_coverage_status"] == "sufficient"
    assert report["complete_model_valid_full_evaluations"] == ["eval:synthetic_a"]
    assert not report["formal_validation_ready"]


def test_missing_full_cell_is_insufficient(tmp_path):
    from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
    session, items, _ = build_mock(tmp_path)
    items = [replace(items[0], corner_id=c, analysis=a) for c in CANONICAL_CORNER_ORDER for a in ("op", "ac", "transient")][:-1]
    output = session.run(items)
    assert coverage(output["results"], items, output["skips"])["engineering_coverage_status"] == "insufficient"


def test_partial_full_performance_failure_does_not_fill_exact(tmp_path):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): "valid_hard_fail", ("synthetic_a", "ac"): "missing_evidence"})
    output = session.run(items)
    assert len(output["results"]) == 2 and output["results"][0]["action"]["candidate"] == "continue"
    assert coverage(output["results"], items, output["skips"])["exact_violation_created_by_adapter"] is False


def test_parser_exception_preserves_fee_and_blocks_following(tmp_path):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): ValueError("synthetic corrupt data")})
    output = session.run(items)
    assert output["results"][0]["measurement"]["event"] == "parse_error"
    assert output["accounting"]["confirmed_process_calls"] == 1 and output["accounting"]["total_seconds"] == .5
    assert Path(session.ledger.rows()[0]["directory"], "receipt.json").is_file()


def test_exit_error_cannot_be_hidden_by_parser(tmp_path):
    session, items, _ = build_mock(tmp_path, behavior="exit_error")
    output = session.run(items)
    assert output["results"][0]["measurement"]["event"] == "simulation_error" and len(output["results"]) == 1


@pytest.mark.parametrize("dimension", ["main_processes", "op", "ac", "transient", "simulator_seconds", "wall_seconds"])
def test_cohort_limits_independent_of_global(tmp_path, dimension):
    limits = budget()
    if dimension in {"main_processes", "op", "ac", "transient"}: limits["cohorts"]["ota_calibration"][dimension] = 0
    elif dimension == "simulator_seconds": limits["cohorts"]["ota_calibration"][dimension] = 29
    session, items, clock = build_mock(tmp_path, limits=limits)
    index = 1 if dimension == "ac" else 2 if dimension == "transient" else 0
    if dimension == "wall_seconds":
        session.execute(items[0]); clock.value += limits["cohorts"]["ota_calibration"][dimension]
        index = 1
    with pytest.raises(ProtocolError): session.execute(items[index])


@pytest.mark.parametrize("value", [-1, True, 1.5, "2", None])
def test_invalid_count_caps_refused(tmp_path, value):
    limits = budget(); limits["main_processes"] = value
    with pytest.raises(RuntimeError): build_mock(tmp_path, limits=limits)


@pytest.mark.parametrize("value", [-1., float("nan"), float("inf"), True, "1", None])
def test_invalid_time_caps_refused(tmp_path, value):
    limits = budget(); limits["simulator_seconds"] = value
    with pytest.raises(RuntimeError): build_mock(tmp_path, limits=limits)


def test_independent_handles_cannot_double_reserve(tmp_path):
    session, items, _ = build_mock(tmp_path)
    session.ledger.reserve(items[0])
    second = Ledger(session.ledger.path, session.ledger.root, binding=session.ledger.binding, auth=session.ledger.auth,
                    budget=session.ledger.budget, wall_clock=session.ledger.wall_clock)
    with pytest.raises(ProtocolError): second.reserve(items[3])
    assert len(second.rows()) == 1


def test_finished_analysis_cannot_restart_as_main(tmp_path):
    session, items, _ = build_mock(tmp_path)
    session.execute(items[0])
    with pytest.raises(ProtocolError): session.execute(items[0])
    assert len(session.backend.processes) == 1


def test_idempotent_finish_and_changed_receipt_rejected(tmp_path):
    session, items, _ = build_mock(tmp_path)
    result = session.execute(items[0]); row = session.ledger.rows()[0]
    session.ledger.finish(row["run_id"], started=True, elapsed=row["process_seconds"], event=row["event"], receipt=row["receipt"])
    assert session.ledger.summary()["attempts"] == 1
    with pytest.raises(ProtocolError):
        session.ledger.finish(row["run_id"], started=True, elapsed=0, event=row["event"], receipt=row["receipt"])


def test_fee_authority_refuses_omitted_or_negative_receipt(tmp_path):
    session, items, _ = build_mock(tmp_path)
    result = session.execute(items[0]); row = session.ledger.rows()[0]
    record = {"run_id": row["run_id"], "process_calls": 1, "process_seconds": .5}
    session.ledger.verify_records([record], items[0].parameter_hash, "synthetic_engine")
    with pytest.raises(ProtocolError): session.ledger.verify_records([], items[0].parameter_hash, "synthetic_engine")
    with pytest.raises(ProtocolError): session.ledger.verify_records([dict(record, process_seconds=-1)], items[0].parameter_hash, "synthetic_engine")


def test_retry_type_reserve_not_transferable(tmp_path):
    limits = budget(); limits["cohorts"]["ota_calibration"]["retry_analyses"] = ["ac"]
    session, items, _ = build_mock(tmp_path, behavior="host_io", limits=limits)
    with pytest.raises(ConfirmedHostIO): session.execute(items[0])
    parent = session.ledger.rows()[0]["run_id"]
    approval = {"status": "approved", "binding": session.ledger.binding, "retry_of": parent,
                "classification": "confirmed_temporary_host_io", "approval_record_id": "synthetic", "evidence_hash": "synthetic"}
    with pytest.raises(ProtocolError): session.ledger.reserve(items[0], retry_of=parent, retry_approval=approval)


def test_real_cli_execution_without_authorization_is_blocked(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("synthetic_test_calibration_cli", Path("scripts/task9_9_calibration.py"))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    starts = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: starts.append(args))
    with pytest.raises(ProtocolError): module.main(["--execute"])
    assert starts == []


@pytest.mark.parametrize("bad_field", ["status", "holdout_execution_authorized", "seal_intact", "seal_precedes_calibration_results", "calibration_report_hash"])
def test_holdout_requires_every_opening_gate(bad_field):
    import importlib.util
    spec = importlib.util.spec_from_file_location("synthetic_holdout_cli", Path("scripts/task9_9_calibration.py"))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    report = {"fixture_checks_pass": True, "engineering_coverage_status": "sufficient", "global_anomalies": []}
    record = {"status": "approved", "holdout_execution_authorized": True, "binding": {}, "approval_record_id": "synthetic",
              "calibration_report_hash": digest(report), "seal_intact": True, "seal_precedes_calibration_results": True}
    module.validate_holdout_open(record, binding={}, calibration_report=report, clearance_costs_verified=True)
    record[bad_field] = None
    with pytest.raises(ProtocolError): module.validate_holdout_open(record, binding={}, calibration_report=report, clearance_costs_verified=True)


def test_synthetic_schedule_not_development_or_unsealed_holdout_reuse():
    params = decode_unit_candidate([.123]*12)
    sample = {"sample_id": "synthetic_test_vector", "parameters": params, "parameters_hash": digest(params),
              "data_tier": "future_validation", "development_sample": False, "generated_after_freeze": True,
              "partition": "fresh_calibration", "final_benchmark_hash": "a"*64, "parent_sample_id": None}
    items = fixed_schedule([sample], session_id="synthetic", purpose="ota_calibration", final_benchmark_hash="a"*64)
    assert len(items) == 45 and all(i.policy.evaluation_mode == "full" for i in items)
    with pytest.raises(ProtocolError): fixed_schedule([dict(sample, development_sample=True)], session_id="synthetic", purpose="ota_calibration", final_benchmark_hash="a"*64)
    with pytest.raises(ProtocolError): fixed_schedule([sample], session_id="synthetic", purpose="ota_holdout", final_benchmark_hash="a"*64)


def test_slow_preparation_wall_expiry_is_confirmed_unstarted(tmp_path):
    session, items, clock = build_mock(tmp_path)
    def too_slow(item, directory): clock.value += session.ledger.budget["wall_seconds"]
    session.prepare = too_slow
    with pytest.raises(ProtocolError): session.run(items)
    report = session.ledger.summary()
    assert report["confirmed_process_calls"] == 0 and report["total_seconds"] == 0
    assert report["entered_evaluations"] == 1 and not session.backend.processes


def test_synthetic_holdout_approval_cannot_skip_calibration_coverage(tmp_path):
    session, items, _ = build_mock(tmp_path)
    record = {"status": "approved", "binding": session.ledger.binding, "holdout_execution_authorized": True,
              "approval_record_id": "synthetic", "seal_intact": True, "seal_precedes_calibration_results": True,
              "approved_item_hashes": ["synthetic"]}
    with pytest.raises(ProtocolError): session.ledger.authorize_holdout(record)


def test_closeout_partial_full_never_marks_full_feasible(tmp_path):
    session, items, _ = build_mock(tmp_path)
    output = session.run(items)
    for row in evaluation_closeout(output["results"], items, output["skips"]):
        assert row["coverage_status"] == "partial" and row["physical_feasibility"] == "undetermined"
        assert row["exact_robust_violation"] is None


def test_closeout_reliable_invalid_not_measured_infeasible(tmp_path):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): "model_invalid"})
    output = session.run(items)
    first = evaluation_closeout(output["results"], items, output["skips"])[0]
    assert first["evaluation_status"] == "model_invalid" and first["physical_feasibility"] == "undetermined"
    assert first["target_acceptance"] == "model_rejected" and first["linked_not_run_count"] == 2


def test_future_plan_exact_partitions_not_old_7140():
    import importlib.util
    spec = importlib.util.spec_from_file_location("synthetic_prepare_freeze", Path("scripts/task9_9_prepare_freeze.py"))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    plan = module.proposed_plan(); totals = plan["budget"]
    assert totals["main_processes"] == 558 and totals["retry_processes"] == 3
    assert [s["count"] for s in plan["stages"]] == [18, 8, 4]
    for k in ("main_processes", "retry_processes", "op", "ac", "transient", "simulator_seconds"):
        assert sum(c[k] for c in totals["cohorts"].values()) == totals[k]
    assert plan["new_simulation_authorized"] is False and plan["old_7140_process_proposal_authorized"] is False


def synthetic_fixture_directory(tmp_path, case):
    if case["kind"] == "splitter":
        nv = [1.8, .8, .8, .9, .9, .9, .1, .1, .1, .1, 5e-6, 5e-6, 1e-5]
        dv = [5e-6, .8, .7, .5, .2, 1e-4, 1e-6]*2 + [1e-5, .9, .1, .5, .2, 1e-4, 1e-6]
    elif case["kind"] == "mirror":
        nv = [1.8, 1.8, 1.8, 1.1, 1.1, 1.1, 1.1, 1., 1., 1e-5, 1e-5, 1e-5, 0, 0, 1e-5, 1e-5, 1e-5]
        dv = [1e-5, .7, .7, .5, .2, 1e-4, 1e-6] + [1e-5, .7, .8, .5, .2, 1e-4, 1e-6]
    else:
        s = 1.8 if case["polarity"] == "pfet" else 0.
        sign = -1 if case["polarity"] == "pfet" else 1
        nv = [s+sign*(-.1 if case["reverse"] else .6), s+sign*.9, s, s, 1.8]
        dv = [1e-5, .9, .1 if case["reverse"] else .6, .5, .2, 1e-4, 1e-6]
    nc, dc = vectors(case)
    for name, columns, values in (("fixture_nodes.dat", nc, nv), ("fixture_devices.dat", dc, dv)):
        (tmp_path/name).write_text("scale "+" ".join(columns)+"\n0 "+" ".join(f"{v:.17g}" for v in values)+"\n")
    (tmp_path/"circuit.cir").write_text(render_fixture(case, ("models/invariant.spice", "models/nfet.corner.spice", "models/pfet.corner.spice")))
    (tmp_path/"ngspice.log").write_text("Doing analysis at TEMP = 27\n")
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir() if p.is_file()}


@pytest.mark.parametrize("case_id", ["single_nfet_tt__nominal_normal", "single_pfet_tt__nominal_normal",
                    "single_nfet_tt__nominal_reverse", "single_pfet_tt__nominal_reverse", "splitter_tt__nominal", "mirror_tt__nominal"])
def test_synthetic_fixture_raw_tables_and_kcl(tmp_path, case_id):
    case = next(c for c in fixture_cases() if c["id"] == case_id)
    hashes = synthetic_fixture_directory(tmp_path, case)
    result = parse_fixture(case, tmp_path, expected_hashes=hashes, returncode=0)
    assert result["event"] == case["expected_event"]
    assert len(result["diagnostics"]) == len(layout(case)[2])


@pytest.mark.parametrize("returncode,log", [(7, ""), (0, "PPerror: synthetic export failure\n")])
def test_fixture_process_log_error_precedes_missing_output(tmp_path, returncode, log):
    case = fixture_cases()[0]
    (tmp_path/"ngspice.log").write_text(log)
    result = parse_fixture(case, tmp_path, expected_hashes={}, returncode=returncode)
    assert result["event"] == "simulation_error" and "fixture_nodes.dat" in result["evidence_issues"]


def test_fixture_sensor_kcl_mismatch_rejected(tmp_path):
    case = next(c for c in fixture_cases() if c["id"] == "mirror_tt__nominal")
    hashes = synthetic_fixture_directory(tmp_path, case)
    values = list(map(float, (tmp_path/"fixture_nodes.dat").read_text().splitlines()[1].split()[1:]))
    values[-1] = 0
    dv = list(map(float, (tmp_path/"fixture_devices.dat").read_text().splitlines()[1].split()[1:]))
    with pytest.raises(ProtocolError): check_fixture_values(case, values, dv)


def test_fixture_invalid_columns_not_silently_accepted(tmp_path):
    from circuitpilot.task9_9_model_validity import EvidenceProblem
    case = fixture_cases()[0]
    hashes = synthetic_fixture_directory(tmp_path, case)
    path = tmp_path/"fixture_devices.dat"
    path.write_text(path.read_text().replace("[id]", "[wrong]"))
    hashes[path.name] = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(EvidenceProblem): parse_fixture(case, tmp_path, expected_hashes=hashes, returncode=0)


def test_prestart_identity_failure_records_current_and_remaining_not_run(tmp_path):
    session, items, _ = build_mock(tmp_path, verify=lambda: False)
    with pytest.raises(ProtocolError): session.run(items)
    assert len(session.ledger.links()) == 6
    assert session.ledger.links()[0]["reason"] == "prestart_global_stop"
    assert session.ledger.summary()["entered_evaluations"] == 0


def test_model_state_and_measurement_validity_separate(tmp_path):
    session, items, _ = build_mock(tmp_path, events={("synthetic_a", "op"): "model_invalid"})
    result = session.run(items)["results"][0]
    assert result["measurement"]["measurement_status"] == "valid"
    assert result["measurement"]["model_validity"] == "invalid"
    assert result["action"]["physical_feedback"] is False


def test_environment_capture_is_no_process_not_windows_platform_shell_probe():
    import importlib.util
    spec = importlib.util.spec_from_file_location("synthetic_file_only_env", Path("scripts/task9_9_prepare_freeze.py"))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    environment = module.capture_environment()  # existing session Popen guard is active
    assert environment["host_identity"] == host_identity() and environment["ngspice_version_probes"] == 0
