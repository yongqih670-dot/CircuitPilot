"""No real subprocesses or generated OTA samples: counterexamples and fixed mock suites."""
from dataclasses import asdict, replace
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

from tests.test_task9_9_calibration_readiness import build_mock, Clock, Backend, Process, ConfirmedHostIO
from circuitpilot.task9_9_calibration_session import Item, Ledger, Session, VERSION, RealBackend, ConfirmedTemporaryHostIO
from circuitpilot.task9_9_calibration_protocol import Policy, ProtocolError, LOCAL_GATES
from circuitpilot.task9_9_calibration_resolution import resolve, ledger_results, fixture_pass
from circuitpilot.task9_9_calibration_entry import coverage, evaluation_closeout
from circuitpilot.task9_9_calibration_fixtures import fixture_cases
from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
from circuitpilot.task9_9_spec import digest


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec); spec.loader.exec_module(result)
    return result


@pytest.fixture(scope="session",autouse=True)
def bind_successor_tests(record_testsuite_property):
    paths=list(Path("src/circuitpilot").glob("task9_9_calibration_*.py"))
    paths += [Path(p) for p in ("scripts/task9_9_calibration.py","scripts/task9_9_prepare_freeze.py",
        "scripts/task9_9_freeze_audit.py","tests/test_task9_9_freeze_integration.py")]
    def inventory():return {p.as_posix():sha256(p.read_bytes()).hexdigest() for p in paths}
    before=inventory()
    cli=module("identity_only_test_entry",Path("scripts/task9_9_calibration.py"))
    manifest,_=cli.verify_candidate()  # file hashing only, Popen guard is active
    record_testsuite_property("successor_implementation_candidate_hash",manifest["implementation_candidate_hash"])
    record_testsuite_property("successor_source_inventory",digest(before))
    record_testsuite_property("new_real_ngspice_starts","0")
    record_testsuite_property("data_tier","synthetic_mock_not_independent_validation")
    yield
    assert inventory()==before


@pytest.mark.parametrize("pid_seconds,wait_seconds,expected_timeout,halt", [
    (5, 29, 25, True), (5, 25, 25, False), (0, 31, 30, True), (0, 30, 30, False)])
def test_start_pid_wait_share_single_deadline(tmp_path, monkeypatch, pid_seconds, wait_seconds, expected_timeout, halt):
    session, items, clock = build_mock(tmp_path)
    original = session.ledger.started
    def slow_pid(*args): clock.value += pid_seconds; original(*args)
    monkeypatch.setattr(session.ledger, "started", slow_pid)
    class Timed(Process):
        def wait(self, timeout):
            assert timeout == expected_timeout
            clock.value += wait_seconds
            return 0
    session.backend.start = lambda d: Timed(clock)
    session.execute(items[0])
    assert session.ledger.rows()[0]["process_seconds"] == pid_seconds+wait_seconds
    assert (session.ledger.summary()["session_state"] == "halt") == halt
    assert session.ledger.summary()["budget_verified"] is not halt


@pytest.mark.parametrize("where", ["before_reserve", "during_prepare", "during_identity"])
def test_wall_reservation_not_just_not_expired(tmp_path, where):
    session, items, clock = build_mock(tmp_path)
    cap = session.ledger.budget["wall_seconds"]
    if where == "before_reserve": clock.value += cap-.25
    if where == "during_prepare": session.prepare = lambda i,d: setattr(clock, "value", clock.value+cap-29)
    if where == "during_identity":
        calls = []
        def verify():
            calls.append(True)
            if len(calls) == 2: clock.value += cap-29
            return True
        session.verify_identity = verify
    with pytest.raises(ProtocolError): session.execute(items[0])
    assert not session.backend.processes
    assert session.ledger.summary()["confirmed_process_calls"] == 0


def test_cleanup_overrun_is_billed_and_cannot_be_softened(tmp_path):
    session, items, clock = build_mock(tmp_path)
    class SlowCleanup(Process):
        def wait(self, timeout):
            if timeout > 1:
                clock.value += 30
                raise subprocess.TimeoutExpired("mock", timeout)
            clock.value += 1
            return 0
    session.backend.start = lambda d: SlowCleanup(clock)
    with pytest.raises(subprocess.TimeoutExpired): session.execute(items[0])
    assert session.ledger.summary()["total_seconds"] == 31
    assert session.ledger._meta()["state"] == "halt"
    assert not session.ledger.summary()["budget_verified"]
    assert session.ledger._meta()["cohort_lifecycles"]["ota_calibration"]["status"] == "terminated"


def test_start_and_pid_exhaust_deadline_still_cleanup(tmp_path, monkeypatch):
    session, items, clock = build_mock(tmp_path)
    original = session.ledger.started
    def slow(*args): clock.value += 30; original(*args)
    monkeypatch.setattr(session.ledger, "started", slow)
    with pytest.raises(subprocess.TimeoutExpired): session.execute(items[0])
    assert session.backend.processes[0].actions == ["terminate"]
    assert session.ledger.summary()["total_seconds"] == 30.5


def test_unknown_runtime_never_becomes_reserve_cost(tmp_path):
    session, items, clock = build_mock(tmp_path, behavior="unkillable")
    with pytest.raises(BaseException): session.execute(items[0])
    clock.value += 300
    reopened = Ledger(session.ledger.path, session.ledger.root, binding=session.ledger.binding,
        auth=session.ledger.auth, budget=session.ledger.budget, wall_clock=clock)
    assert reopened.summary()["total_seconds"] is None
    assert reopened.summary()["unresolved_reserved_seconds"] == 30
    assert not reopened.summary()["accounting_verified"]
    with pytest.raises(ProtocolError): reopened.reserve(items[1])


def test_exact_wall_reservation_boundary_allowed(tmp_path):
    session,items,clock=build_mock(tmp_path)
    clock.value += session.ledger.budget["wall_seconds"]-30
    session.execute(items[0])
    assert session.ledger.summary()["confirmed_process_calls"]==1
    assert session.ledger.summary()["budget_verified"]


@pytest.mark.parametrize("window",["cohort","global"])
def test_actual_active_stage_and_global_timeouts_block_start(tmp_path,window):
    session,fixtures,groups,clock=fixed_mock_suite(tmp_path)
    session.run(fixtures)
    session.execute(groups["ota_calibration"][0])
    if window=="cohort":
        started=session.ledger._meta()["cohort_lifecycles"]["ota_calibration"]["started_wall"]
        clock.value=started+5400-.25
    else:clock.value=session.ledger._meta()["started_wall"]+10800-.25
    previous=len(session.ledger.rows())
    with pytest.raises(ProtocolError):session.execute(groups["ota_calibration"][1])
    assert len(session.ledger.rows())==previous


def test_manual_review_wait_is_not_free_time(tmp_path):
    session,items,clock=build_mock(tmp_path,behavior="host_io")
    with pytest.raises(ConfirmedHostIO):session.execute(items[0])
    parent=session.ledger.rows()[-1]
    clock.value += session.ledger.budget["wall_seconds"]-.25
    session.backend.behavior="ok"
    with pytest.raises(ProtocolError):session.execute(items[0],retry_of=parent["run_id"],retry_approval=approve_retry(session,parent))
    assert len(session.ledger.rows())==1


def fixed_mock_suite(tmp_path, scenario="normal"):
    """18+8*45+4*45 metadata only. No Sobol, decode, or formal sample files."""
    prep = module("synthetic_plan", Path("scripts/task9_9_prepare_freeze.py"))
    budget = prep.proposed_plan()["budget"]
    clock = Clock()
    binding = {"implementation_candidate_hash": "mock_outer", "engine_candidate_hash": "mock_inner",
               "ledger_path": str((tmp_path/"ledger.sqlite3").resolve()), "output_root": str((tmp_path/"runs").resolve())}
    auth = {"status": "approved", "binding": binding, "synthetic_test_authorized": True,
            "allow_local_model_rejection": True, "real_simulation_authorized": False}
    ledger = Ledger(tmp_path/"ledger.sqlite3", tmp_path/"runs", binding=binding, auth=auth, budget=budget, wall_clock=clock)
    fixtures = [Item(f"mock:{c['id']}", c['id'], digest(c), c['corner_id'], "op", "fixture_calibration",
        Policy("fixture_calibration", "full", c['target_type'], c['expected_event'], True)) for c in fixture_cases()]
    groups = {}
    for cohort, count in (("ota_calibration",8), ("ota_holdout",4)):
        groups[cohort] = [Item(f"mock:{cohort}:{n}", f"mock_{cohort}_{n}", f"mock_parameter_identity_{n}", c, a,
            cohort, Policy(cohort,"full","ordinary_calibration",None,True))
            for n in range(count) for c in CANONICAL_CORNER_ORDER for a in ("op","ac","transient")]
    backend = Backend(clock)
    class FastProcess(Process):
        def wait(self, timeout): clock.value += .01; return 0
    backend.start = lambda d: FastProcess(clock)
    def parse(item, directory, run_id, code):
        event = item.policy.expected_event or "valid_pass"
        if scenario == "reject" and item.candidate_id == "mock_ota_calibration_0" and item.analysis == "ac": event = "model_invalid"
        if scenario == "system_error" and item.candidate_id == "mock_ota_calibration_0": event = "coordinate_error"
        return {"event": event, "local_gates": dict.fromkeys(LOCAL_GATES, True), "data_tier": "synthetic_mock"}
    session = Session(ledger,backend,prepare=lambda i,d: None,parse=parse,verify_identity=lambda: True,monotonic=clock)
    return session, fixtures, groups, clock


def approve_retry(session, parent):
    return {"status":"approved", "binding":session.ledger.binding,"retry_of":parent["run_id"],
        "classification":"confirmed_temporary_host_io","approval_record_id":"mock_specific_user_approval",
        "evidence_hash":digest(parent["receipt"])}


def open_mock_holdout(session, items):
    record = {"status":"approved","binding":session.ledger.binding,"holdout_execution_authorized":True,
        "approval_record_id":"mock_holdout_approval", "seal_intact":True,"seal_precedes_calibration_results":True,
        "approved_item_hashes":[digest(asdict(i)) for i in items]}
    session.ledger.authorize_holdout(record)
    return record


@pytest.mark.parametrize("scenario", ["normal", "reject", "system_error", "time_insufficient"])
def test_complete_synthetic_schedule(tmp_path, scenario):
    session, fixtures, groups, clock = fixed_mock_suite(tmp_path, scenario)
    session.run(fixtures)
    finished = session.ledger._meta()["cohort_lifecycles"]["fixture_calibration"]
    clock.value += 901  # not a retroactive fixture timeout
    assert session.ledger.summary()["budget_verified"]
    assert session.ledger._meta()["cohort_lifecycles"]["fixture_calibration"] == finished
    if scenario == "time_insufficient":
        clock.value = session.ledger._meta()["started_wall"] + 10800-.25
        with pytest.raises(ProtocolError): session.run(groups["ota_calibration"])
        assert len(session.ledger.rows()) == 18
        return
    output = session.run(groups["ota_calibration"])
    report = coverage(output["results"], groups["ota_calibration"], output["skips"])
    if scenario == "system_error":
        assert report["engineering_coverage_status"] == "insufficient"
        assert session.ledger.summary()["session_state"] == "halt"
        with pytest.raises(ProtocolError): open_mock_holdout(session, groups["ota_holdout"])
        return
    assert report["engineering_coverage_status"] == "sufficient"
    if scenario == "reject":
        close = evaluation_closeout(output["results"], groups["ota_calibration"], output["skips"])[0]
        assert close["evaluation_status"] == "model_invalid" and close["target_acceptance"] == "model_rejected"
        assert close["physical_feasibility"] == "undetermined" and close["exact_robust_violation"] is None
        assert close["linked_not_run_count"] == 43
    opening = open_mock_holdout(session, groups["ota_holdout"])
    session.ledger.authorize_holdout(opening)  # identical record idempotent
    holdout = session.run(groups["ota_holdout"])
    assert coverage(holdout["results"],groups["ota_holdout"],holdout["skips"])["engineering_coverage_status"] == "sufficient"
    assert session.ledger.summary()["budget_verified"]
    assert session.ledger._meta()["global_lifecycle"]["status"] == "completed"
    previous = session.ledger.summary()
    clock.value += 20000
    assert session.ledger.summary() == previous
    assert previous["attempts"] == (515 if scenario == "reject" else 558)


@pytest.mark.parametrize("cohort,kind", [("fixture_calibration","op"),("ota_calibration","ac"),("ota_holdout","transient")])
@pytest.mark.parametrize("retry_succeeds", [True,False])
def test_full_approved_retry_to_closeout_and_stage_gate(tmp_path, cohort, kind, retry_succeeds):
    session, fixtures, groups, clock = fixed_mock_suite(tmp_path)
    if cohort != "fixture_calibration": session.run(fixtures)
    if cohort == "ota_holdout":
        session.run(groups["ota_calibration"]); open_mock_holdout(session,groups["ota_holdout"])
    suite = fixtures+groups["ota_calibration"] if cohort != "ota_holdout" else groups["ota_holdout"]
    target = next(i for i in suite if i.cohort == cohort and i.analysis == kind)
    original_prepare = session.prepare; original_start = session.backend.start
    active = {"target":False,"failed":False}
    def prepare(item,directory):
        active["target"] = item == target
        original_prepare(item,directory)
    def start(directory):
        if active["target"] and not active["failed"]:
            active["failed"] = True
            raise ConfirmedHostIO("mock temporary host I/O")
        return original_start(directory)
    session.prepare, session.backend.start = prepare,start
    # Already-completed fixture is not rerun when testing the later two cohorts.
    if cohort == "ota_calibration": suite = groups["ota_calibration"]
    with pytest.raises(ConfirmedHostIO): session.run(suite)
    parent = session.ledger.rows()[-1]
    assert parent["event"] == "host_io" and session.ledger._meta()["state"] == "await_review"
    record = approve_retry(session,parent)
    if not retry_succeeds:
        session.backend.start = lambda d: (_ for _ in ()).throw(ConfirmedHostIO("mock retry also failed"))
        with pytest.raises(ConfirmedHostIO): session.execute(target,retry_of=parent["run_id"],retry_approval=record)
        with pytest.raises(ProtocolError): session.run(suite,resume=True)
        assert session.ledger.summary()["retry_attempts"] == 1
        assert resolve(ledger_results(session.ledger),session.ledger.links())["recovered_attempt_ids"] == []
        return
    session.execute(target,retry_of=parent["run_id"],retry_approval=record)
    output = session.run(suite,resume=True)
    assert parent["run_id"] in resolve(output["results"],output["skips"])["recovered_attempt_ids"]
    fixture_rows = [r for r in ledger_results(session.ledger) if r["item"]["cohort"] == "fixture_calibration"]
    assert fixture_pass(fixture_rows)
    calibration = [r for r in ledger_results(session.ledger) if r["item"]["cohort"] == "ota_calibration"]
    if cohort != "ota_holdout":
        assert coverage(calibration,groups["ota_calibration"],session.ledger.links())["engineering_coverage_status"] == "sufficient"
        open_mock_holdout(session,groups["ota_holdout"])
        session.run(groups["ota_holdout"])
    rows = session.ledger.rows()
    assert len(rows) == 559 and session.ledger.summary()["retry_attempts"] == 1
    assert session.ledger.summary()["confirmed_process_calls"] == 558
    assert session.ledger.summary()["entered_evaluations"] == 30
    assert session.ledger.summary()["budget_verified"]


@pytest.mark.parametrize("corner_index", [0,3,14])
def test_model_rejection_after_valid_prefix_not_systemic(tmp_path, corner_index):
    session, fixtures, groups, _ = fixed_mock_suite(tmp_path)
    suite = groups["ota_calibration"][:90]
    original = session.parse
    def parse(item,*args):
        r = original(item,*args)
        if item.candidate_id == suite[0].candidate_id and item.corner_id == CANONICAL_CORNER_ORDER[corner_index] and item.analysis == "ac":
            r["event"] = "model_invalid"
        return r
    session.parse = parse
    out = session.run(suite)
    first = evaluation_closeout(out["results"],suite,out["skips"])[0]
    assert first["target_acceptance"] == "model_rejected" and first["evaluation_status"] == "model_invalid"
    assert first["physical_feasibility"] == "undetermined" and first["exact_robust_violation"] is None
    assert first["linked_not_run_count"] == 43-corner_index*3
    assert session.ledger._meta()["state"] == "active"


@pytest.mark.parametrize("gate", [g for g in LOCAL_GATES if g not in {
    "terminated","costs_verified","budget_available","remaining_cases_preregistered"}])
def test_prefix_model_rejection_missing_gate_globally_stops(tmp_path, gate):
    session, items, _ = build_mock(tmp_path)
    def parse(item,*args):
        gates = dict.fromkeys(LOCAL_GATES,True); gates[gate] = False
        # Authoritative gates are recomputed by the runner. Sabotage their actual sources.
        return {"event":"valid_pass" if item.analysis == "op" else "model_invalid","local_gates":gates}
    session.parse = parse
    out = session.run(items)
    assert session.ledger._meta()["state"] == "halt"
    assert evaluation_closeout(out["results"],items,out["skips"])[0]["target_acceptance"] == "partial_or_blocked"


@pytest.mark.parametrize("field,value", [("status","proposal_only"),("binding",{}),("classification","parse_error"),
    ("retry_of","other"),("approval_record_id",None),("evidence_hash",None)])
def test_bad_retry_records_cannot_be_selected(tmp_path, field, value):
    session,items,_ = build_mock(tmp_path,behavior="host_io")
    with pytest.raises(ConfirmedHostIO): session.execute(items[0])
    parent = session.ledger.rows()[-1]; record = approve_retry(session,parent)
    session.backend.behavior = "ok"
    session.execute(items[0],retry_of=parent["run_id"],retry_approval=record)
    rows = ledger_results(session.ledger)
    rows[-1]["retry_approval"] = dict(record,**{field:value})
    with pytest.raises(ProtocolError): resolve(rows)


def test_real_backend_prelaunch_host_io_is_auditable_without_start(tmp_path, monkeypatch):
    executable = tmp_path/"not_a_real_executable"; executable.write_bytes(b"mock byte identity")
    binding = {"final_benchmark_hash":"a"*64}
    auth = {"status":"approved","binding":binding,"real_simulation_authorized":True,
            "final_definition_approved":True,"approval_record_id":"mock"}
    backend = RealBackend(executable,sha256(executable.read_bytes()).hexdigest(),auth,binding)
    original = Path.open
    def failed(path,*args,**kwargs):
        if path.name == "console.log":
            error = OSError("mock sharing violation"); error.winerror = 32; raise error
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,"open",failed)
    with pytest.raises(ConfirmedTemporaryHostIO) as error: backend.start(tmp_path)
    assert error.value.confirmed_not_started and error.value.temporary_host_io


def test_cli_has_real_review_paths_and_fails_closed_without_auth():
    cli = module("synthetic_cli",Path("scripts/task9_9_calibration.py"))
    for flag in ("--retry-record","--model-clearance-record","--review-record","--holdout-open-record"):
        with pytest.raises(ProtocolError,match="authorization"):
            cli.main(["--execute",flag,"not_present.json"])


def cli_mock_environment(tmp_path, monkeypatch, event):
    """Exercise the actual CLI/receipt paths. Every launch is an injected fake backend.

    A shortened synthetic schedule tests CLI plumbing only; complete 558-step control
    and holdout gates are tested separately above. No valid OTA sample is created.
    """
    cli = module("integration_cli",Path("scripts/task9_9_calibration.py"))
    session, items, clock = build_mock(tmp_path/"engine")
    binding = dict(session.ledger.binding, final_benchmark_hash=digest({}),
        implementation_candidate_hash="mock_cli", runner_version=VERSION)
    session.ledger.db.close()
    # Use a distinct, never-reset file for this mock real-source CLI session.
    binding.update(ledger_path=str((tmp_path/"cli.sqlite3").resolve()),output_root=str((tmp_path/"cli_runs").resolve()))
    plan = {"budget":session.ledger.budget}; env={"executable_path":"never_launched","executable_hash":"mock"}
    plan_path=tmp_path/"calibration_holdout_plan.json"; plan_path.write_text(json.dumps(plan))
    binding.update(engine_candidate_hash="synthetic_engine",environment_hash=digest(env),
        plan_semantic_hash=digest(plan),plan_byte_hash=sha256(plan_path.read_bytes()).hexdigest())
    manifest={"implementation_candidate_hash":"mock_cli","engine_candidate_hash":"synthetic_engine"}
    freeze=tmp_path/"mock_freeze.json"
    freeze.write_text(json.dumps({"status":"approved","implementation_candidate_hash":"mock_cli",
        "final_benchmark_hash":binding["final_benchmark_hash"],"definition":{}}))
    auth={"status":"approved","binding":binding,"real_simulation_authorized":True,
        "final_definition_approved":True,"approval_record_id":"synthetic_cli_approval_not_a_real_authorization",
        "final_freeze_record_path":str(freeze),"session_id":"mock", "allow_local_model_rejection":True,
        "approved_item_hashes":[digest(asdict(i)) for i in items],"approved_purposes":["ota_calibration"]}
    auth_path=tmp_path/"mock_auth.json";auth_path.write_text(json.dumps(auth))
    samples=tmp_path/"mock_metadata_not_OTA_samples.json"
    samples.write_text(json.dumps([{"parameters_hash":f"mock_{n}","data_tier":"synthetic_mock"} for n in range(8)]))
    includes=tmp_path/"mock_includes.json";includes.write_text("{}")
    monkeypatch.setattr(cli,"DEST",tmp_path)
    monkeypatch.setattr(cli,"verify_candidate",lambda:(manifest,env))
    monkeypatch.setattr(cli,"expected_final_definition",lambda *args:{})
    monkeypatch.setattr(cli,"fixed_schedule",lambda *args,**kwargs:items)
    monkeypatch.setattr(cli,"fixture_cases",lambda:[])
    monkeypatch.setattr(cli,"Ledger",lambda *args,**kwargs:Ledger(*args,**kwargs,wall_clock=clock))
    flags={"failed":False,"target":False}
    class FakeAdapter:
        def __init__(self,**kwargs): pass
        def prepare(self,item,directory):
            flags["target"]=item==items[1]
            (directory/"circuit.cir").write_text("identical synthetic input")
            (directory/"raw_mock.txt").write_text("synthetic observation; not SPICE")
        def parse(self,item,directory,run_id,code):
            hashes={p.name:sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}
            gates=dict.fromkeys(LOCAL_GATES,True);gates["systemic_clearance_bound"]=False
            return {"event":"model_invalid" if event=="model_invalid" and item==items[1] else "valid_pass",
                    "local_gates":gates,"raw_file_hashes":hashes}
    class FakeRealBackend:
        source_kind="real_ngspice"
        def __init__(self,executable,hash_,auth_,binding_):self.auth,self.binding=auth_,binding_
        def start(self,directory):
            if event=="host_io" and flags["target"] and not flags["failed"]:
                flags["failed"]=True;raise ConfirmedHostIO("CLI mock host-I/O")
            return Process(clock)
    monkeypatch.setattr(cli,"MeasurementAdapter",FakeAdapter)
    monkeypatch.setattr(cli,"RealBackend",FakeRealBackend)
    base=["--execute","--authorization",str(auth_path),"--samples",str(samples),"--includes",str(includes)]
    return cli,base,binding,auth,plan["budget"],clock


@pytest.mark.parametrize("event",["host_io","model_invalid"])
def test_actual_cli_consumes_review_or_single_retry_records(tmp_path,monkeypatch,event,capsys):
    cli,args,binding,auth,budget,clock=cli_mock_environment(tmp_path,monkeypatch,event)
    if event=="host_io":
        with pytest.raises(ConfirmedHostIO):cli.main(args)
    else:cli.main(args)
    ledger=Ledger(Path(binding["ledger_path"]),Path(binding["output_root"]),binding=binding,auth=auth,
                  budget=budget,source_kind="real_ngspice",wall_clock=clock)
    parent=ledger.rows()[-1]
    review={"status":"approved","binding":binding,"run_id":parent["run_id"],
            "approval_record_id":"mock_manual_review","evidence_hash":digest(parent["receipt"])}
    review_path=tmp_path/"review.json";review_path.write_text(json.dumps(review))
    cli.main(args+["--review-record",str(review_path)])
    assert ledger.records("manual_review_no_resume")
    if event=="host_io":
        record={"status":"approved","binding":binding,"retry_of":parent["run_id"],
            "approval_record_id":"mock_one_retry","classification":"confirmed_temporary_host_io",
            "evidence_hash":digest(parent["receipt"])}
        flag="--retry-record"
    else:
        record=dict(review,evidence_hash=digest(parent["receipt"]["measurement"]["raw_file_hashes"]),
                    systemic_assessment="candidate_local_only")
        flag="--model-clearance-record"
    path=tmp_path/"specific_operation.json";path.write_text(json.dumps(record))
    cli.main(args+[flag,str(path)])
    assert ledger._meta()["state"]=="active"
    assert len(ledger.rows())==(7 if event=="host_io" else 5)
    assert ledger.rows()[1]["run_id"]==parent["run_id"]
    reports=sorted(tmp_path.glob("ota_calibration_coverage_*.json"))
    final=next(json.loads(p.read_text()) for p in reports if json.loads(p.read_text())["global_anomalies"]==[])
    first=final["per_evaluation"][0]
    assert first["target_acceptance"]==("partial_or_blocked" if event=="host_io" else "model_rejected")
    assert first["physical_feasibility"]=="undetermined"
    # Repeating the exact approval cannot rerun a completed analysis.
    with pytest.raises(ProtocolError):cli.main(args+[flag,str(path)])
    assert len(ledger.rows())==(7 if event=="host_io" else 5)
    capsys.readouterr()


@pytest.mark.parametrize("file",["circuit.cir","lifecycle.json"])
def test_real_route_retry_rejects_changed_archived_evidence(tmp_path,monkeypatch,file,capsys):
    cli,args,binding,auth,budget,clock=cli_mock_environment(tmp_path,monkeypatch,"host_io")
    with pytest.raises(ConfirmedHostIO):cli.main(args)
    ledger=Ledger(Path(binding["ledger_path"]),Path(binding["output_root"]),binding=binding,auth=auth,
        budget=budget,source_kind="real_ngspice",wall_clock=clock)
    parent=ledger.rows()[-1]
    record={"status":"approved","binding":binding,"retry_of":parent["run_id"],
        "classification":"confirmed_temporary_host_io","approval_record_id":"mock_retry",
        "evidence_hash":digest(parent["receipt"])}
    path=tmp_path/"retry.json";path.write_text(json.dumps(record))
    (Path(parent["directory"])/file).write_text("{}" if file=="lifecycle.json" else "changed input")
    with pytest.raises(ProtocolError):cli.main(args+["--retry-record",str(path)])
    assert len(ledger.rows())==2
    assert ledger.summary()["retry_attempts"]==0
    capsys.readouterr()


def test_actual_cli_opens_holdout_only_with_same_ledger_coverage(tmp_path,monkeypatch,capsys):
    cli,args,binding,auth,budget,clock=cli_mock_environment(tmp_path,monkeypatch,"none")
    # Replace only the synthetic schedule/metadata; use real Ledger approval logic.
    # No parameter values or generated independent samples are constructed here.
    suite,fixtures,groups,_=fixed_mock_suite(tmp_path/"suite_metadata_only")
    plan={"budget":suite.ledger.budget}
    plan_path=tmp_path/"calibration_holdout_plan.json";plan_path.write_text(json.dumps(plan))
    binding.update(plan_semantic_hash=digest(plan),plan_byte_hash=sha256(plan_path.read_bytes()).hexdigest())
    auth.update(binding=binding,approved_item_hashes=[digest(asdict(i)) for i in fixtures+groups["ota_calibration"]])
    auth["approved_purposes"]=["fixture_calibration","ota_calibration"]
    Path(args[args.index("--authorization")+1]).write_text(json.dumps(auth))
    monkeypatch.setattr(cli,"fixture_cases",fixture_cases)
    # Match the CLI's fixture evaluation IDs to its fixed constructor.
    cli_fixtures=[replace(i,evaluation_id=f"mock:{i.candidate_id}:fixture") for i in fixtures]
    auth["approved_item_hashes"]=[digest(asdict(i)) for i in cli_fixtures+groups["ota_calibration"]]
    Path(args[args.index("--authorization")+1]).write_text(json.dumps(auth))
    monkeypatch.setattr(cli,"fixed_schedule",lambda *a,**kw:groups[kw["purpose"]])
    class Adapter:
        def __init__(self,**kw):pass
        def prepare(self,item,directory):(directory/"circuit.cir").write_text("synthetic input, not SPICE")
        def parse(self,item,directory,run_id,code):
            return {"event":item.policy.expected_event or "valid_pass","local_gates":dict.fromkeys(LOCAL_GATES,True)}
    monkeypatch.setattr(cli,"MeasurementAdapter",Adapter)
    cli.main(args)
    report_path=next(tmp_path.glob("ota_calibration_coverage_*.json"))
    report=json.loads(report_path.read_text())
    assert report["fixture_checks_pass"] and report["engineering_coverage_status"]=="sufficient"
    sample_path=tmp_path/"sealed_mock_metadata_not_OTA_samples.json"
    sample_path.write_text(json.dumps([{"parameters_hash":f"mock_holdout_{n}","data_tier":"synthetic_mock"} for n in range(4)]))
    opening={"status":"approved","binding":binding,"holdout_execution_authorized":True,
        "approval_record_id":"synthetic_open_record_not_user_approval","calibration_report_path":str(report_path),
        "calibration_report_hash":digest(report),"seal_intact":True,"seal_precedes_calibration_results":True,
        "plaintext_samples_sha256":sha256(sample_path.read_bytes()).hexdigest(),
        "approved_item_hashes":[digest(asdict(i)) for i in groups["ota_holdout"]]}
    opening_path=tmp_path/"synthetic_opening.json";opening_path.write_text(json.dumps(opening))
    holdout_args=list(args);holdout_args[holdout_args.index("--samples")+1]=str(sample_path)
    holdout_args += ["--purpose","ota_holdout","--holdout-open-record",str(opening_path)]
    # An unapproved proposal is rejected before plaintext or any child is touched.
    bad=dict(opening,status="proposal_only")
    opening_path.write_text(json.dumps(bad))
    with pytest.raises(ProtocolError):cli.main(holdout_args)
    opening_path.write_text(json.dumps(opening))
    cli.main(holdout_args)
    ledger=Ledger(Path(binding["ledger_path"]),Path(binding["output_root"]),binding=binding,auth=auth,
        budget=plan["budget"],source_kind="real_ngspice",wall_clock=clock)
    assert len(ledger.rows())==558 and ledger.summary()["budget_verified"]
    assert ledger._meta()["cohort_lifecycles"]["ota_holdout"]["status"]=="completed"
    capsys.readouterr()
