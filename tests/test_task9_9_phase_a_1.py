"""A.1 regression suite: every execution is fake; real Popen always forbidden."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from threading import get_ident

import pytest
import yaml

from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.experiments.seeding import initialize_seeds
from circuitpilot.experiments.optimizers.task9_9_differential_evolution import CandidateV3DifferentialEvolution
from circuitpilot.task9_9_accounting import AccountingProtocolError, charges, validate_records
from circuitpilot.task9_9_development_runner import (
    ANALYSES, PLAN_SHA256, AuthorizationError, BudgetStop, DevelopmentLedger, DevelopmentRunner,
    RealNgspiceBackend, RecoveryRequired, TransientHostIOError, development_designs,
    load_development_plan, check_budget_limits,
)
from circuitpilot.task9_9_evidence import FILE_ROLES, StageAttemptError, parse_stage_directory, seal_stage
from circuitpilot.task9_9_evaluator import evaluate_candidate, evaluate_stage
from circuitpilot.task9_9_fitness import compare_for_search
from circuitpilot.task9_9_spec import (
    ROOT, SPEC_DIRECTORY, IDENTITY_DIRECTORY, candidate_identity_hash, constraint_ids,
    digest, expected_identity, load_requirements,
)
from task9_9_fixtures import bundle, parameters, stage
from test_task9_9_de_and_evidence import synthetic_op_directory


@pytest.fixture(autouse=True)
def no_real_process(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("REAL PROCESS LAUNCH FORBIDDEN, including version queries")
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    # Close SQLite handles before Windows removes each pytest temp directory.
    ledgers=[]
    original_init=DevelopmentLedger.__init__
    def tracked_init(self,*args,**kwargs):
        try: original_init(self,*args,**kwargs)
        finally:
            if hasattr(self,"connection"): ledgers.append((self,get_ident()))
    monkeypatch.setattr(DevelopmentLedger,"__init__",tracked_init)
    yield
    for ledger,owner in ledgers:
        if owner==get_ident(): ledger.close()


class Clock:
    def __init__(self): self.value = 1000.
    def __call__(self): return self.value
    def advance(self, value): self.value += value


def authorization(kind="fake"):
    return {"schema_version": "task9_9_development_authorization_a1_v1", "approved": True,
        "scope": "development_only", "backend_kind": kind, "approval_id": "FAKE-TEST-ONLY",
        "user_approval_reference": "synthetic test fixture NOT HUMAN APPROVAL",
        "plan_file_sha256": PLAN_SHA256, "plan_hash": digest(load_development_plan()),
        "candidate_benchmark_hash": candidate_identity_hash(),
        "executable_hash": load_requirements()["configuration"]["executable_hash"]}


class FakeProcess:
    pid = 9876
    def __init__(self, clock, mode="success"):
        self.clock, self.mode, self.waits = clock, mode, 0
        self.terminated = self.killed = False
    def wait(self, timeout):
        self.waits += 1
        if self.mode == "interrupt":
            self.clock.advance(1)
            raise KeyboardInterrupt()
        if self.mode in ("timeout", "kill", "unkillable") and self.waits == 1:
            self.clock.advance(29.8)
            raise subprocess.TimeoutExpired("fake", timeout)
        if self.mode in ("kill", "unkillable") and self.waits == 2:
            self.clock.advance(.1)
            raise subprocess.TimeoutExpired("fake", timeout)
        if self.mode == "unkillable":
            raise subprocess.TimeoutExpired("fake", timeout)
        self.clock.advance(.1 if self.mode in ("timeout", "kill") else .5)
        return 7 if self.mode == "failed" else -15 if self.terminated else 0
    def terminate(self): self.terminated = True
    def kill(self): self.killed = True


class FakeBackend:
    kind = "fake"
    def __init__(self, clock, mode="success"):
        self.clock, self.mode, self.starts, self.process = clock, mode, 0, None
    def validate(self): pass
    def start(self, directory, log):
        self.starts += 1
        if self.mode == "spawn_error": raise OSError("fake launch rejected before start")
        log.write(b"Doing analysis at TEMP = 27\n")
        if self.mode == "log_error": log.write(b"PPerror: fake output command failed\n")
        for name in {name for files in FILE_ROLES.values() for name in files.values()}:
            (directory / name).write_bytes(b"FAKE FILE NOT A REAL MEASUREMENT\n")
        self.process = FakeProcess(self.clock, self.mode)
        return self.process


def fake_parser(directory, **kwargs):
    # This hook is ONLY for runner state/accounting tests, never real parsing.
    result = stage(kwargs["kind"], kwargs["corner_id"], kwargs["parameters"])
    result.update(run_id=kwargs["run_id"], process_status=kwargs["process_status"],
        returncode=kwargs["returncode"], process_seconds=kwargs["process_seconds"])
    for artifact in result["artifacts"].values(): artifact["run_id"] = result["run_id"]
    for role, filename in {"netlist": "circuit.cir", "log": "ngspice.log"}.items():
        content = (directory / filename).read_bytes()
        result["artifacts"][role] = {"content": content, "sha256": sha256(content).hexdigest(), "run_id": result["run_id"]}
    return seal_stage(result)


def frozen_config():
    return load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml").circuit_config


def runtime(tmp_path, mode="success"):
    clock = Clock()
    ledger = DevelopmentLedger(tmp_path / "ledger.sqlite", authorization(), backend_kind="fake", clock=clock)
    backend = FakeBackend(clock, mode)
    return ledger, backend, DevelopmentRunner(ledger, backend, clock=clock), clock


def execute(runner, tmp_path, kind="op", design="frozen_bounds_midpoint", corner="tt__nominal", **kwargs):
    return runner.execute(design, corner, kind, base_config=frozen_config(), include_paths=("inv", "nfet", "pfet"),
        output_root=tmp_path / "output", parser=kwargs.pop("parser", fake_parser), **kwargs)


@pytest.mark.parametrize("status,code,log,partial", [
    ("timeout", None, "", False), ("failed", 1, "", False),
    ("success", 0, "PPerror: wrdata failed\nquit succeeded", False),
    ("success", 0, "Doing analysis at TEMP = 27", False),
    ("failed", 2, "", True),
])
def test_failure_precedence_and_attempt_survives_missing_files(tmp_path, status, code, log, partial):
    (tmp_path / "ngspice.log").write_text(log)
    if partial: (tmp_path / "op_nodes.dat").write_text("bad incomplete output")
    hashes = {path.name: sha256(path.read_bytes()).hexdigest() for path in tmp_path.iterdir()}
    with pytest.raises(StageAttemptError) as caught:
        parse_stage_directory(tmp_path, kind="op", corner_id="tt__nominal", parameters=parameters(),
            base_config=frozen_config(), run_id="new_failed_attempt", expected_file_hashes=hashes,
            process_status=status, returncode=code, process_seconds=1.2)
    expected = "missing_evidence" if status == "success" and "PPerror" not in log else "simulation_error"
    exc = caught.value
    assert exc.status == expected
    attempt = exc.attempt
    assert attempt["process_calls"] == 1 and attempt["process_seconds"] == 1.2
    assert attempt["process_status"] == status
    assert any(issue["status"] == "missing_evidence" for issue in attempt["evidence_issues"])
    assert attempt["metrics"] == {} and attempt["measurement_status"] in ("unavailable", "partial_invalid")
    result = evaluate_stage(attempt, corner_id="tt__nominal", kind="op", parameter_hash=digest(parameters()))
    assert result["evaluation_status"] == expected and not result["constraints"]
    assert result["evidence_issues"]
    evidence = bundle()
    evidence["corners"][0]["stages"]["op"] = attempt
    evaluated = evaluate_candidate(evidence)
    assert evaluated["process_calls"] == 1 and evaluated["feasibility_status"] == "undetermined"
    assert evaluated["partial_feedback"]["violation_lower_bound"] is None


def test_failed_process_preserves_corrupt_hash_as_secondary_issue(tmp_path):
    (tmp_path / "op_nodes.dat").write_text("corrupt")
    with pytest.raises(StageAttemptError) as caught:
        parse_stage_directory(tmp_path, kind="op", corner_id="tt__nominal", parameters=parameters(),
            base_config=frozen_config(), run_id="fail", expected_file_hashes={"op_nodes.dat": "0"*64},
            process_status="timeout", returncode=None, process_seconds=30)
    assert caught.value.status == "simulation_error"
    assert any(row["status"] == "measurement_invalid" for row in caught.value.attempt["evidence_issues"])


def test_zero_exit_log_error_not_masked_by_later_success(tmp_path):
    config, hashes = synthetic_op_directory(tmp_path)
    path = tmp_path / "ngspice.log"
    path.write_text("PPerror: syntax\nDoing analysis at TEMP = 27\nall done\n")
    hashes[path.name] = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(StageAttemptError) as caught:
        parse_stage_directory(tmp_path, kind="op", corner_id="tt__nominal", parameters=parameters(),
            base_config=config, run_id="log_failure", expected_file_hashes=hashes,
            process_status="success", returncode=0, process_seconds=0)
    assert caught.value.status == "simulation_error"


@pytest.mark.parametrize("calls", [True, False, -1, 1.5, 1., "1", None, float("nan"), float("inf")])
def test_invalid_process_calls_are_protocol_errors(calls):
    evidence = bundle()
    evidence["corners"][0]["stages"]["op"]["process_calls"] = calls
    with pytest.raises(AccountingProtocolError): evaluate_candidate(evidence)


@pytest.mark.parametrize("elapsed", [True, False, -1, -.01, float("nan"), float("inf"), -float("inf"), "0", None, []])
def test_invalid_time_is_never_budget_credit(elapsed):
    evidence = bundle()
    evidence["corners"][0]["stages"]["op"]["process_seconds"] = elapsed
    with pytest.raises(AccountingProtocolError): evaluate_candidate(evidence)


@pytest.mark.parametrize("elapsed", [0, 0., .1, 30, 420.])
def test_normal_synthetic_time_values(elapsed):
    evidence = bundle()
    evidence["corners"][0]["stages"]["op"]["process_seconds"] = elapsed
    assert evaluate_candidate(evidence)["accumulated_ngspice_seconds"] == elapsed


@pytest.mark.parametrize("field", ["process_calls", "process_seconds"])
def test_missing_charge_fields_not_defaulted(field):
    evidence = bundle()
    del evidence["corners"][0]["stages"]["op"][field]
    with pytest.raises(AccountingProtocolError): evaluate_candidate(evidence)


def test_unstarted_and_started_failed_billing_distinct():
    assert charges({"process_status": "not_started", "process_calls": 0, "process_seconds": 0}) == (0, 0)
    assert charges({"process_status": "timeout", "process_calls": 1, "process_seconds": 30}) == (1, 30)
    for status,calls,elapsed in [("success",0,0), ("not_started",1,0), ("not_started",0,1)]:
        with pytest.raises(AccountingProtocolError): charges({"process_status":status,"process_calls":calls,"process_seconds":elapsed})


def test_real_source_requires_ledger_even_zero_time():
    evidence = bundle()
    evidence["source_kind"] = "real_ngspice"
    evidence["corners"][0]["stages"]["op"]["process_seconds"] = 0
    with pytest.raises(AccountingProtocolError, match="ledger authority"): evaluate_candidate(evidence)


@pytest.mark.parametrize("field,bad", [("approved",False), ("scope","formal_validation"), ("plan_hash","0"*64),
    ("plan_file_sha256","0"*64), ("candidate_benchmark_hash","0"*64), ("approval_id",None),
    ("user_approval_reference",None), ("executable_hash","0"*64), ("backend_kind","real_ngspice")])
def test_authorization_binding_blocks_before_any_process(tmp_path, field, bad):
    auth = authorization(); auth[field] = bad
    with pytest.raises(AuthorizationError): DevelopmentLedger(tmp_path / "denied.sqlite", auth, backend_kind="fake")
    assert not (tmp_path / "denied.sqlite").exists()


def test_actual_unapproved_proposal_cannot_launch_real_backend(tmp_path):
    proposal = load_development_plan()
    with pytest.raises(AuthorizationError):
        DevelopmentLedger(tmp_path / "real_denied.sqlite", proposal, backend_kind=RealNgspiceBackend.kind)
    ledger,backend,_,clock = runtime(tmp_path)
    with pytest.raises(AuthorizationError):
        DevelopmentRunner(ledger, RealNgspiceBackend(Path("nonexistent_ngspice.exe")), clock=clock)
    assert backend.starts == 0
    with pytest.raises(AuthorizationError):
        RealNgspiceBackend(Path("nonexistent_ngspice.exe")).start(tmp_path, None)


def test_fake_start_failure_has_no_actual_process_charge(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path, "spawn_error")
    with pytest.raises(OSError): execute(runner,tmp_path)
    assert backend.starts == 1
    assert ledger.totals()["actual_process_calls"] == 0
    assert ledger.totals()["actual_process_seconds"] == 0
    assert ledger.totals()["allocated_process_slots"] == 1
    assert ledger.totals()["halt_reason"]


@pytest.mark.parametrize("kind,analyses", [("op",(1,0,0)), ("ac",(1,1,0)), ("transient",(0,0,1))])
def test_analysis_charges_include_extra_ac_op(tmp_path, kind, analyses):
    ledger,backend,runner,_ = runtime(tmp_path)
    measured = execute(runner,tmp_path,kind)
    receipt = ledger.receipt(measured["run_id"])
    assert tuple(receipt["allocated_analyses"]) == analyses
    assert receipt["process_calls"] == 1 and receipt["process_seconds"] == .5
    assert Path(receipt["output_directory"]).is_dir()
    assert (Path(receipt["output_directory"]) / "raw_manifest.json").is_file()
    assert backend.starts == 1


@pytest.mark.parametrize("mode", ["timeout", "kill", "failed", "log_error"])
def test_failure_and_timeout_charged_without_auto_retry(tmp_path, mode):
    ledger,backend,runner,_ = runtime(tmp_path,mode)
    measured = execute(runner,tmp_path)
    assert evaluate_stage(measured, corner_id="tt__nominal", kind="op", parameter_hash=measured["parameter_hash"])["evaluation_status"] == "simulation_error"
    assert backend.starts == 1 and ledger.totals()["actual_process_calls"] == 1
    assert ledger.totals()["actual_process_seconds"] > 0
    if mode in ("timeout","kill"): assert backend.process.terminated
    if mode == "kill": assert backend.process.killed
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts == 1


def test_unconfirmed_termination_does_not_release_or_restart(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path,"unkillable")
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path)
    assert ledger.totals()["unresolved_reserved_seconds"] == 30
    assert ledger.totals()["actual_process_calls"] == 0
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts == 1


def test_parser_exception_preserves_raw_and_cost(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path)
    def bad_parser(*args,**kwargs): raise ValueError("fake parse exception")
    with pytest.raises(ValueError): execute(runner,tmp_path,parser=bad_parser)
    row = ledger._all()[0]
    assert row["process_calls"] == 1 and row["process_seconds"] == .5
    assert row["measurement_status"] == "parser_exception"
    assert (Path(row["output_directory"]) / "raw_manifest.json").exists()
    assert (Path(row["output_directory"]) / "op_nodes.dat").exists()
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts == 1


def test_actual_parser_failure_retains_receipt(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path)
    # Fake output is deliberately invalid; exercise the real read-only parser.
    result = execute(runner,tmp_path,parser=parse_stage_directory)
    assert result["parser_failure"] and result["process_seconds"] == .5
    assert ledger.totals()["halt_reason"]
    assert backend.starts == 1


def test_unique_directories_primary_cannot_repeat_or_read_old_output(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path)
    first = execute(runner,tmp_path)
    second = execute(runner,tmp_path,"ac")
    assert first["run_id"] != second["run_id"]
    assert ledger.receipt(first["run_id"])["output_directory"] != ledger.receipt(second["run_id"])["output_directory"]
    with pytest.raises(AuthorizationError, match="no implicit"): execute(runner,tmp_path)
    assert backend.starts == 2


def test_four_corner_subset_complete_is_not_full_pvt(tmp_path):
    ledger,backend,runner,_ = runtime(tmp_path)
    for design in development_designs():
        results = [execute(runner,tmp_path,kind,design,corner) for corner in load_development_plan()["corners"] for kind in ANALYSES]
        result = runner.evaluate_development(design,results)
        assert result["development_execution_status"] == "subset_complete"
        assert result["coverage_status"] == "partial" and result["feasibility_status"] == "undetermined"
        assert not result["full_pvt_complete"] and result["exact_robust_violation"] is None
        assert len(result["intentionally_not_scheduled_corners"]) == 13
        assert result["scheduled_missing_analyses"] == []
    totals = ledger.totals()
    assert backend.starts == totals["actual_process_calls"] == 12
    assert totals["allocated_analysis_calls"] == {"op_calls":8,"ac_calls":4,"transient_calls":4}
    assert totals["retries"] == 0
    assert runner.development_status()["development_execution_status"] == "subset_complete"
    assert not runner.development_status()["full_pvt_complete"]


def test_development_partial_distinguishes_unscheduled_and_missing(tmp_path):
    ledger,_,runner,_ = runtime(tmp_path)
    measured = execute(runner,tmp_path)
    result = runner.evaluate_development("frozen_bounds_midpoint",[measured])
    assert result["development_execution_status"] == "subset_partial"
    assert len(result["scheduled_missing_analyses"]) == 5
    assert len(result["intentionally_not_scheduled_corners"]) == 13


def test_restart_keeps_budget_and_pending_reservation(tmp_path):
    ledger,_,_,clock = runtime(tmp_path)
    row = ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    ledger.close()
    reopened = DevelopmentLedger(tmp_path/"ledger.sqlite",authorization(),backend_kind="fake",clock=clock)
    assert reopened.totals()["allocated_process_slots"] == 1
    assert reopened.totals()["unresolved_reserved_seconds"] == 30
    with pytest.raises(RecoveryRequired): reopened.reserve("frozen_bounds_midpoint","tt__nominal","ac",input_hash="b"*64,output_root=tmp_path/"out")
    with pytest.raises(RecoveryRequired): reopened.recover(row["run_id"],lambda _:None)


def test_concurrent_reservation_atomic_and_no_overspend(tmp_path):
    auth,clock=authorization(),Clock()
    ledger=DevelopmentLedger(tmp_path/"ledger.sqlite",auth,backend_kind="fake",clock=clock); ledger.close()
    def reserve(kind):
        other=DevelopmentLedger(tmp_path/"ledger.sqlite",auth,backend_kind="fake",clock=clock)
        try:
            return other.reserve("frozen_bounds_midpoint","tt__nominal",kind,input_hash="a"*64,output_root=tmp_path/"out")["run_id"]
        except RecoveryRequired: return "blocked"
        finally: other.close()
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(reserve,["op","ac"]))
    assert results.count("blocked")==1
    ledger=DevelopmentLedger(tmp_path/"ledger.sqlite",auth,backend_kind="fake",clock=clock)
    assert ledger.totals()["allocated_process_slots"]==1


def test_confirmed_recovery_idempotent_and_charge_conservative_time(tmp_path):
    # Phase B supersedes the old assumption that a 30 s hold proves runtime.
    ledger,_,_,_=runtime(tmp_path)
    row=ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    ledger.mark_start_intent(row["run_id"]); ledger.mark_started(row["run_id"],123)
    proof={"run_id":row["run_id"],"pid":123,"confirmed_terminated":True,"evidence_reference":"fake OS observation",
        "process_status":"interrupted","returncode":-15,"process_seconds":None}
    first=ledger.recover(row["run_id"],lambda _:proof)
    second=ledger.recover(row["run_id"],lambda _:proof)
    assert first==second and ledger.totals()["actual_process_calls"]==0
    assert first["state"]=="unresolved" and first["process_seconds"] is None
    assert ledger.totals()["actual_process_seconds"]==0  # reconciled known subtotal only
    assert ledger.totals()["unresolved_reserved_seconds"]==30
    assert not ledger.totals()["budget_verified"] and ledger.totals()["has_fee_uncertainty"]
    with pytest.raises(AccountingProtocolError):
        ledger.verify_records([],row["parameter_hash"],candidate_identity_hash())
    assert ledger.totals()["halt_reason"]


def test_interruption_keeps_uncertain_charge_and_blocks_restart(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path,"interrupt")
    with pytest.raises(KeyboardInterrupt): execute(runner,tmp_path)
    assert ledger.totals()["unresolved_reserved_seconds"]==30
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


@pytest.mark.parametrize("field,bad",[("process_calls",-1),("process_calls",0),("process_seconds",-.5),("process_seconds",float("nan"))])
def test_ledger_mismatched_fee_halts_future_starts(tmp_path,field,bad):
    ledger,backend,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    measured[field]=bad
    with pytest.raises(AccountingProtocolError):
        # The authority must itself validate; callers cannot bypass by skipping evaluator.
        ledger.verify_records([measured],measured["parameter_hash"],candidate_identity_hash())
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


@pytest.mark.parametrize("variant",["omit","duplicate","wrong_ledger"])
def test_ledger_coverage_mismatch_is_protocol_error(tmp_path,variant):
    ledger,backend,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    records=[] if variant=="omit" else [measured,measured] if variant=="duplicate" else [dict(measured,ledger_id="wrong")]
    with pytest.raises(AccountingProtocolError): ledger.verify_records(records,measured["parameter_hash"],candidate_identity_hash())
    assert ledger.totals()["halt_reason"] and backend.starts==1


def test_tampered_ledger_rows_detected_before_new_start(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    row=ledger.receipt(measured["run_id"]); row["process_seconds"]=-100
    ledger.connection.execute("UPDATE attempts SET payload=? WHERE run_id=?",(json.dumps(row),row["run_id"]))
    with pytest.raises(AccountingProtocolError,match="append-only"): execute(runner,tmp_path,"ac")
    assert backend.starts==1


def test_event_rows_cannot_be_rewritten(tmp_path):
    ledger,_,_,_=runtime(tmp_path)
    with pytest.raises(sqlite3.IntegrityError,match="append only"): ledger.connection.execute("DELETE FROM events")


@pytest.mark.parametrize("failure",["time","wall","op","ac","transient","process"])
def test_each_budget_dimension_checked_before_launch(tmp_path,failure):
    ledger,backend,runner,clock=runtime(tmp_path)
    values={"process_slots":0,"analysis_calls":(0,0,0),"charged_seconds":0,"pending_seconds":0,"elapsed_wall":0}
    if failure=="wall": values["elapsed_wall"]=1800
    elif failure=="time": values["charged_seconds"]=391
    elif failure=="process": values["process_slots"]=14
    else:
        values["analysis_calls"]={"op":(10,0,0),"ac":(0,5,0),"transient":(0,0,4)}[failure]
    kind="transient" if failure=="transient" else "ac"
    with pytest.raises(BudgetStop): check_budget_limits(load_development_plan(),next_kind=kind,**values)
    assert backend.starts==0


def test_scope_and_design_identity_fixed(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    with pytest.raises(AuthorizationError): ledger.reserve("other_design","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    with pytest.raises(AuthorizationError): ledger.reserve("frozen_bounds_midpoint","ss__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    assert len(development_designs())==2 and backend.starts==0


def test_explicit_host_io_retry_billed_once_and_reserve_cannot_transfer(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    def io_fault(*args,**kwargs): raise TransientHostIOError("identified temporary fake host IO")
    with pytest.raises(TransientHostIOError): execute(runner,tmp_path,parser=io_fault)
    failed=ledger._all()[0]
    assert failed["process_calls"]==1 and failed["measurement_status"]=="host_io_error"
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    recovered=execute(runner,tmp_path,retry_of=failed["run_id"],retry_reason="transient_host_io")
    assert recovered["run_id"]!=failed["run_id"]
    assert ledger.totals()["actual_process_calls"]==2 and ledger.totals()["retries"]==1
    with pytest.raises(AuthorizationError): execute(runner,tmp_path,retry_of=failed["run_id"],retry_reason="transient_host_io")
    assert backend.starts==2
    retry=ledger.receipt(recovered["run_id"])
    assert retry["input_hash"]==failed["input_hash"] and retry["retry_of"]==failed["run_id"]


def test_retry_ac_has_extra_op_and_two_retry_hard_limit(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    def io_fault(*args,**kwargs): raise TransientHostIOError("fake IO")
    parents=[]
    for kind in ("op","ac"):
        with pytest.raises(TransientHostIOError): execute(runner,tmp_path,kind,parser=io_fault)
        parent=ledger._all()[-1]; parents.append(parent)
        execute(runner,tmp_path,kind,retry_of=parent["run_id"],retry_reason="transient_host_io")
    assert ledger.totals()["retries"]==2
    assert ledger.totals()["allocated_analysis_calls"]=={"op_calls":4,"ac_calls":2,"transient_calls":0}
    with pytest.raises(TransientHostIOError): execute(runner,tmp_path,"op",corner="ff__high_v_low_t",parser=io_fault)
    parent=ledger._all()[-1]
    with pytest.raises(BudgetStop): execute(runner,tmp_path,"op",corner="ff__high_v_low_t",retry_of=parent["run_id"],retry_reason="transient_host_io")
    assert backend.starts==5


def test_transient_cannot_use_op_ac_retry_reserve(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    def io_fault(*args,**kwargs): raise TransientHostIOError("fake IO")
    with pytest.raises(TransientHostIOError): execute(runner,tmp_path,"transient",parser=io_fault)
    parent=ledger._all()[-1]
    with pytest.raises(BudgetStop): execute(runner,tmp_path,"transient",retry_of=parent["run_id"],retry_reason="transient_host_io")
    assert backend.starts==1


def test_mixed_full_hierarchy_comparison_has_cycle_counterexample():
    a,c=evaluate_candidate(bundle()),evaluate_candidate(bundle())
    ids=constraint_ids()
    for result,first,second,progress in [(a,0.,1.,0),(c,1.,0.,2)]:
        vector=dict.fromkeys(ids,0.); vector[ids[0]]=first; vector[ids[1]]=second
        result.update(mode="full",coverage_status="complete",feasibility_status="measured_infeasible",
            exact_robust_violation=1.,exact_constraint_violation_vector=vector)
        result["partial_feedback"].update(violation_lower_bound=1.,passed_stages=progress)
    b=deepcopy(a); b.update(mode="hierarchical",coverage_status="partial",exact_robust_violation=None)
    b["partial_feedback"]["passed_stages"]=1
    assert compare_for_search(a,c)<0 and compare_for_search(c,b)<0 and compare_for_search(b,a)<0


def test_planned_rand1bin_hierarchy_rejects_full_and_checkpoint_mode_change(tmp_path):
    config=replace(load_experiment_config(ROOT/"research/sky130/two_stage_ota/task7_frozen.yaml"),method="de",
        optimizer_config={"population_size":4,"mutation":.8,"recombination":.7,"strategy":"rand1bin"})
    de=CandidateV3DifferentialEvolution(config,initialize_seeds(9909))
    params=de.ask(); result=evaluate_candidate(bundle()); result["parameter_hash"]=digest(params)
    with pytest.raises(Exception,match="mixed feedback forbidden"): de.tell_evaluation(params,result)
    assert de._pending is not None and de.get_history()==()
    result["mode"]="hierarchical"; de.tell_evaluation(params,result)
    path=tmp_path/"checkpoint.json"; de.save_state(path)
    full=CandidateV3DifferentialEvolution(config,initialize_seeds(9909),feedback_mode="full")
    with pytest.raises(Exception,match="checkpoint identity mismatch"): full.load_state(path)


def test_original_phase_a_artifacts_and_identity_preserved():
    lock=json.loads((SPEC_DIRECTORY/"phase_a_1/parent_phase_a_records_lock.json").read_text())
    assert digest(lock["files"])==lock["inventory_sha256"]
    for row in lock["files"]:
        raw=(ROOT/row["path"]).read_bytes()
        assert len(raw)==row["bytes"] and sha256(raw).hexdigest()==row["sha256"],row["path"]
    old=yaml.safe_load((SPEC_DIRECTORY/"benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    new=yaml.safe_load((IDENTITY_DIRECTORY/"benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    parent=yaml.safe_load((SPEC_DIRECTORY/"phase_a_1/benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    assert parent["parent_candidate_benchmark_hash"]==old["candidate_benchmark_hash"]
    assert new["parent_candidate_benchmark_hash"]==parent["candidate_benchmark_hash"]
    assert new["candidate_benchmark_hash"]!=old["candidate_benchmark_hash"]
    assert new["requirements_hash"]==old["requirements_hash"] and new["fitness_semantics_hash"]==old["fitness_semantics_hash"]
    assert new["development_simulation_approved"] is False and new["task10_gate"]=="BLOCKED"


def test_huge_integer_time_rejected_as_explicit_protocol_error():
    evidence=bundle(); evidence["corners"][0]["stages"]["op"]["process_seconds"]=10**1000
    with pytest.raises(AccountingProtocolError): evaluate_candidate(evidence)


def test_invalid_accounting_through_evaluator_halts_supplied_authority(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    evidence=bundle(); evidence["source_kind"]="real_ngspice"; evidence["corners"][0]["stages"]["op"]=measured
    measured["process_seconds"]=-1
    with pytest.raises(AccountingProtocolError): evaluate_candidate(evidence,accounting_authority=ledger)
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


def test_fake_ledger_cannot_certify_real_measurements(tmp_path):
    ledger,_,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    evidence=bundle(); evidence["parameters"]=development_designs()["frozen_bounds_midpoint"]
    evidence["source_kind"]="real_ngspice"; evidence["corners"][0]["stages"]["op"]=measured
    with pytest.raises(AccountingProtocolError,match="fake ledger"): evaluate_candidate(evidence,accounting_authority=ledger)


def test_mutated_in_memory_plan_rejected_not_silently_expanded(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    ledger.plan["maximum_totals"]["processes"]=1000
    with pytest.raises(AccountingProtocolError,match="frozen proposal"): execute(runner,tmp_path)
    assert backend.starts==0


def test_finished_but_unparsed_attempt_blocks_next_process(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    row=ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    ledger.mark_start_intent(row["run_id"]); ledger.mark_started(row["run_id"],123)
    ledger.finish(row["run_id"],process_status="success",returncode=0,process_seconds=.5,confirmed_terminated=True)
    with pytest.raises(RecoveryRequired,match="measurement"): execute(runner,tmp_path,"ac")
    assert backend.starts==0 and ledger.totals()["actual_process_calls"]==1


def test_parser_cannot_alter_receipt_to_credit_time(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    def fee_corrupt(directory,**kwargs):
        measured=fake_parser(directory,**kwargs); measured["process_seconds"]=-.5
        return measured
    with pytest.raises(AccountingProtocolError): execute(runner,tmp_path,parser=fee_corrupt)
    assert backend.starts==1 and ledger.totals()["actual_process_seconds"]==.5
    assert ledger.totals()["halt_reason"]


def test_wall_boundary_after_restart_is_not_reset(tmp_path):
    ledger,backend,runner,clock=runtime(tmp_path)
    execute(runner,tmp_path); ledger.close(); clock.advance(1800)
    reopened=DevelopmentLedger(tmp_path/"ledger.sqlite",authorization(),backend_kind="fake",clock=clock)
    restored=DevelopmentRunner(reopened,backend,clock=clock)
    with pytest.raises(BudgetStop,match="wall"): execute(restored,tmp_path,"ac")
    assert backend.starts==1


def test_duplicate_finish_and_retry_fees_are_not_counted_twice(tmp_path):
    ledger,_,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    receipt=ledger.receipt(measured["run_id"])
    for _ in range(2):
        ledger.finish(measured["run_id"],process_status="success",returncode=0,process_seconds=.5,confirmed_terminated=True)
    assert ledger.totals()["actual_process_calls"]==1
    assert ledger.totals()["actual_process_seconds"]==.5
    assert ledger.receipt(measured["run_id"])==receipt


def test_changed_circuit_rejected_before_reservation_and_start(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    changed=replace(frozen_config(),transient_stop_time_s=5e-6)
    with pytest.raises(AuthorizationError,match="frozen circuit"):
        runner.execute("frozen_bounds_midpoint","tt__nominal","op",base_config=changed,
            include_paths=("inv","nfet","pfet"),output_root=tmp_path/"out",parser=fake_parser)
    assert backend.starts==0 and ledger.totals()["allocated_process_slots"]==0


def test_whitespace_output_root_uses_unique_relative_exports(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    output=tmp_path/"path with spaces"
    result=execute(runner,output)
    text=(Path(ledger.receipt(result["run_id"])["output_directory"])/"circuit.cir").read_text()
    assert "wrdata op_nodes.dat " in text and backend.starts==1


def test_exact_budget_boundaries_inclusive_no_hidden_expansion():
    plan=load_development_plan()
    check_budget_limits(plan,process_slots=13,analysis_calls=(9,4,4),charged_seconds=390,
        pending_seconds=0,elapsed_wall=1770,next_kind="ac")
    with pytest.raises(BudgetStop):
        check_budget_limits(plan,process_slots=13,analysis_calls=(9,4,4),charged_seconds=390.0001,
            pending_seconds=0,elapsed_wall=1770,next_kind="ac")
    with pytest.raises(BudgetStop):
        check_budget_limits(plan,process_slots=13,analysis_calls=(9,4,4),charged_seconds=390,
            pending_seconds=0,elapsed_wall=1770.0001,next_kind="ac")


def test_failed_partial_output_column_damage_retained_as_secondary(tmp_path):
    (tmp_path/"op_nodes.dat").write_text("scale WRONG\n0 nan\n")
    hashes={"op_nodes.dat":sha256((tmp_path/"op_nodes.dat").read_bytes()).hexdigest()}
    with pytest.raises(StageAttemptError) as caught:
        parse_stage_directory(tmp_path,kind="op",corner_id="tt__nominal",parameters=parameters(),base_config=frozen_config(),
            run_id="failed_bad_columns",expected_file_hashes=hashes,process_status="failed",returncode=1,process_seconds=1)
    assert caught.value.status=="simulation_error"
    assert any(row["status"]=="measurement_invalid" for row in caught.value.attempt["evidence_issues"])


def test_success_missing_and_damaged_output_stays_missing_evidence(tmp_path):
    (tmp_path/"ngspice.log").write_text("Doing analysis at TEMP = 27\n")
    (tmp_path/"op_nodes.dat").write_text("corrupt")
    hashes={path.name:sha256(path.read_bytes()).hexdigest() for path in tmp_path.iterdir()}
    with pytest.raises(StageAttemptError) as caught:
        parse_stage_directory(tmp_path,kind="op",corner_id="tt__nominal",parameters=parameters(),base_config=frozen_config(),
            run_id="missing_and_damaged",expected_file_hashes=hashes,process_status="success",returncode=0,process_seconds=0)
    assert caught.value.status=="missing_evidence"
    assert any(row["status"]=="measurement_invalid" for row in caught.value.attempt["evidence_issues"])


def test_all_14_fake_attempts_and_failed_retry_costs_reconciled_without_fake_metrics(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    def io_fault(*args,**kwargs): raise TransientHostIOError("identified temporary fake host IO")
    for design in development_designs():
        results=[]
        for corner in load_development_plan()["corners"]:
            for kind in ANALYSES:
                if design=="frozen_bounds_midpoint" and corner=="tt__nominal" and kind in ("op","ac"):
                    with pytest.raises(TransientHostIOError): execute(runner,tmp_path,kind,design,corner,parser=io_fault)
                    failed=ledger._all()[-1]
                    measured=execute(runner,tmp_path,kind,design,corner,retry_of=failed["run_id"],retry_reason="transient_host_io")
                else: measured=execute(runner,tmp_path,kind,design,corner)
                results.append(measured)
        evaluated=runner.evaluate_development(design,results)
        expected=8 if design=="frozen_bounds_midpoint" else 6
        assert evaluated["process_calls"]==expected and len(evaluated["billing_attempts"])==expected
        assert evaluated["coverage_status"]=="partial" and not evaluated["witness_eligible"]
    totals=ledger.totals()
    assert backend.starts==totals["actual_process_calls"]==14
    assert totals["allocated_analysis_calls"]=={"op_calls":10,"ac_calls":5,"transient_calls":4}
    assert runner.development_status()["development_execution_status"]=="subset_complete"


def test_duplicate_development_input_halts_rather_than_deduplicating_fees(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    measured=execute(runner,tmp_path)
    with pytest.raises(AccountingProtocolError,match="duplicate"):
        runner.evaluate_development("frozen_bounds_midpoint",[measured,measured])
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


def test_retired_phase_a_builder_cannot_overwrite_frozen_records():
    import sys
    sys.path.insert(0,str(ROOT/"scripts"))
    from task9_9_phase_a import main
    with pytest.raises(RuntimeError,match="records are frozen"): main()


def test_single_process_time_overrun_charged_and_halts_without_truncation(tmp_path):
    ledger,_,_,_=runtime(tmp_path)
    row=ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    ledger.mark_start_intent(row["run_id"]); ledger.mark_started(row["run_id"],123)
    ledger.finish(row["run_id"],process_status="timeout",returncode=-15,process_seconds=30.2,confirmed_terminated=True)
    assert ledger.totals()["actual_process_seconds"]==30.2
    assert ledger.totals()["halt_reason"]=="process exceeded timeout reservation"
