"""B0 lifecycle and bounded authorization regressions; no real process."""

from asyncio import CancelledError
from copy import deepcopy
import json
from pathlib import Path
import subprocess

import pytest

from circuitpilot.task9_9_accounting import AccountingProtocolError
from circuitpilot.task9_9_development_runner import (
    AuthorizationError, DEVELOPMENT_ORDER, DevelopmentLedger, DevelopmentRunner,
    RecoveryRequired, RUNNER_VERSION, cleanup_started_process,
)
from circuitpilot.task9_9_spec import IDENTITY_DIRECTORY, ROOT, SPEC_DIRECTORY, candidate_identity_hash, digest, expected_identity
from test_task9_9_phase_a_1 import (
    Clock, FakeBackend, authorization, execute, fake_parser, no_real_process, runtime,
)


class LifecycleProcess:
    pid = 12345
    def __init__(self, clock, original=None, *, terminate_error=False, wait_timeout=False,
                 kill_error=False, unconfirmed=False):
        self.clock, self.original = clock, original
        self.terminate_error, self.wait_timeout = terminate_error, wait_timeout
        self.kill_error, self.unconfirmed = kill_error, unconfirmed
        self.events, self.waits = [], 0
        self.terminated = self.killed = False
    def wait(self, timeout):
        self.waits += 1
        self.events.append(("wait",timeout))
        self.clock.advance(.4 if self.waits==1 and self.original is not None else .2)
        if self.waits==1 and self.original is not None: raise self.original
        if (self.wait_timeout and not self.killed) or self.unconfirmed:
            raise subprocess.TimeoutExpired("fake",timeout)
        return -9 if self.killed else -15 if self.terminated else 0
    def terminate(self):
        self.events.append(("terminate",None)); self.clock.advance(.1)
        if self.terminate_error: raise OSError("FAKE terminate failed")
        self.terminated=True
    def kill(self):
        self.events.append(("kill",None)); self.clock.advance(.1)
        if self.kill_error: raise OSError("FAKE kill failed")
        self.killed=True


def lifecycle_runtime(tmp_path, original=None, **options):
    ledger,backend,_,clock=runtime(tmp_path)
    process=LifecycleProcess(clock,original,**options)
    old_start=backend.start
    def start(directory,log):
        old_start(directory,log)
        backend.process=process
        return process
    backend.start=start
    return ledger,backend,DevelopmentRunner(ledger,backend,clock=clock),clock,process


@pytest.mark.parametrize("exception_type",[KeyboardInterrupt,SystemExit,CancelledError,RuntimeError])
def test_wait_interrupt_cancel_and_exception_cleanup_preserves_primary_and_exact_fee(tmp_path,exception_type):
    original=exception_type("FAKE original wait failure")
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path,original)
    with pytest.raises(exception_type) as caught: execute(runner,tmp_path)
    assert caught.value is original and process.terminated
    assert process.events[1:]==[("terminate",None),("wait",1)]
    receipt=ledger._all()[0]
    assert receipt["state"]=="finished" and receipt["process_calls"]==1
    assert receipt["process_seconds"]==pytest.approx(.7)
    assert ledger.totals()["actual_process_seconds"]==pytest.approx(.7)
    assert ledger.totals()["observed_started_processes"]==1
    assert original.task9_9_lifecycle["cleanup"]["confirmed_terminated"]
    path=Path(receipt["output_directory"])/"lifecycle_exception.json"
    evidence=json.loads(path.read_text())
    assert evidence["primary_exception"]["type"]==exception_type.__name__
    assert evidence["ledger_cost_reconciled"]
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


def test_pid_write_failure_cleanup_precedes_any_finish_or_halt_dependency(tmp_path,monkeypatch):
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path)
    original=OSError("FAKE PID ledger write failed")
    def bad_pid(*args): raise original
    monkeypatch.setattr(ledger,"mark_started",bad_pid)
    old_finish=ledger.finish
    def finish(*args,**kwargs):
        assert process.terminated and ("wait",1) in process.events
        return old_finish(*args,**kwargs)
    monkeypatch.setattr(ledger,"finish",finish)
    with pytest.raises(OSError) as caught: execute(runner,tmp_path)
    assert caught.value is original
    assert ledger.totals()["actual_process_calls"]==1
    assert ledger.totals()["actual_process_seconds"]==pytest.approx(.3)
    assert ledger._all()[0]["process_status"]=="failed"
    assert backend.starts==1


def test_permanent_ledger_failure_does_not_prevent_cleanup_or_mask_original(tmp_path,monkeypatch):
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path)
    original=OSError("FAKE persistent storage unavailable")
    def bad(*args,**kwargs): raise original
    for method in ("mark_started","finish","halt","record_lifecycle"): monkeypatch.setattr(ledger,method,bad)
    with pytest.raises(OSError) as caught: execute(runner,tmp_path)
    assert caught.value is original and process.terminated
    lifecycle=original.task9_9_lifecycle
    assert lifecycle["cleanup"]["confirmed_terminated"] and not lifecycle["ledger_cost_reconciled"]
    assert len(lifecycle["secondary_errors"])==3
    assert ledger.totals()["unresolved_reserved_seconds"]==30
    assert not ledger.totals()["budget_verified"]
    assert (Path(ledger._all()[0]["output_directory"])/"lifecycle_exception.json").is_file()
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


@pytest.mark.parametrize("terminate_error",[False,True])
def test_terminate_failure_or_wait_timeout_escalates_to_kill(tmp_path,terminate_error):
    original=KeyboardInterrupt("FAKE cancellation")
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path,original,terminate_error=terminate_error,wait_timeout=True)
    with pytest.raises(KeyboardInterrupt) as caught: execute(runner,tmp_path)
    assert caught.value is original and process.killed
    assert process.events[-2:]==[("kill",None),("wait",1)]
    assert original.task9_9_lifecycle["cleanup"]["confirmed_terminated"]
    assert ledger.totals()["actual_process_seconds"]==pytest.approx(1.)
    assert backend.starts==1


@pytest.mark.parametrize("kill_error",[False,True])
def test_cleanup_cannot_confirm_exit_retains_reservation_and_fee_uncertainty(tmp_path,kill_error):
    original=KeyboardInterrupt("FAKE cancel while running")
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path,original,wait_timeout=True,kill_error=kill_error,unconfirmed=True)
    with pytest.raises(KeyboardInterrupt) as caught: execute(runner,tmp_path)
    assert caught.value is original
    assert process.events[-1]==("wait",1)
    assert not original.task9_9_lifecycle["cleanup"]["confirmed_terminated"]
    totals=ledger.totals()
    assert totals["unresolved_reserved_seconds"]==30
    assert totals["has_fee_uncertainty"] and not totals["budget_verified"]
    assert totals["observed_started_processes"]==1 and totals["reconciled_process_calls"]==0
    assert ledger._all()[0]["state"]=="unresolved"
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    assert backend.starts==1


def test_cleanup_errors_and_second_interrupt_never_replace_primary(tmp_path):
    original=RuntimeError("FAKE primary failure")
    ledger,_,runner,_,process=lifecycle_runtime(tmp_path,original,terminate_error=True,wait_timeout=True,kill_error=True,unconfirmed=True)
    with pytest.raises(RuntimeError) as caught: execute(runner,tmp_path)
    assert caught.value is original
    actions=original.task9_9_lifecycle["cleanup"]["actions"]
    assert len(actions)==4 and all(row["status"]=="error" for row in actions)
    assert not ledger.totals()["budget_verified"]


def test_timeout_cost_reconciled_once_not_again_after_audit_overhead(tmp_path,monkeypatch):
    original=subprocess.TimeoutExpired("fake",30)
    ledger,_,runner,clock,_=lifecycle_runtime(tmp_path,original)
    calls=[]; old_finish=ledger.finish
    def slow_finish(*args,**kwargs):
        calls.append(kwargs["process_seconds"])
        value=old_finish(*args,**kwargs); clock.advance(.5)
        return value
    monkeypatch.setattr(ledger,"finish",slow_finish)
    measured=execute(runner,tmp_path)
    assert len(calls)==1 and measured["process_seconds"]==pytest.approx(.7)
    assert ledger.totals()["actual_process_seconds"]==pytest.approx(.7)


def test_unknown_elapsed_recovery_is_not_actual_30_seconds_or_upper_bound(tmp_path):
    ledger,_,runner,_=runtime(tmp_path)
    row=ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=tmp_path/"out")
    ledger.mark_start_intent(row["run_id"]); ledger.mark_started(row["run_id"],123)
    proof={"run_id":row["run_id"],"pid":123,"confirmed_terminated":True,"evidence_reference":"FAKE host observation",
        "process_status":"interrupted","returncode":-15,"process_seconds":None}
    unresolved=ledger.recover(row["run_id"],lambda _:proof)
    assert unresolved["process_seconds"] is None and unresolved["fee_uncertain"]
    assert unresolved["time_charge_basis"]=="unknown_not_bounded_by_reservation"
    assert ledger.totals()["actual_process_seconds"]==0 and not ledger.totals()["known_elapsed_seconds_is_total"]
    with pytest.raises(RecoveryRequired): execute(runner,tmp_path,"ac")
    # An independent time observation can exceed the allocation hold. It is
    # recorded honestly as an overrun, never truncated to 30 or used to resume.
    known={**proof,"process_seconds":120.}
    final=ledger.recover(row["run_id"],lambda _:known)
    assert final["process_seconds"]==120 and ledger.totals()["actual_process_seconds"]==120
    assert ledger.totals()["halt_reason"]=="process exceeded timeout reservation"


def test_cleanup_requires_integer_confirmed_wait_result():
    clock=Clock(); process=LifecycleProcess(clock)
    process.wait=lambda timeout:None
    result=cleanup_started_process(process)
    assert not result["confirmed_terminated"] and len(result["actions"])==4


def real_test_authorization(tmp_path):
    auth=authorization("real_ngspice")
    auth.update(schema_version="task9_9_development_authorization_phase_b_v2",runner_version=RUNNER_VERSION,
        b0_passed=True,component_hashes=expected_identity()["component_hashes"],
        execution_order=[list(row) for row in DEVELOPMENT_ORDER],primary_process_limit=12,
        retry_requires_new_explicit_user_approval=True,
        ledger_path=str(tmp_path/"real_domain_FAKE_ONLY.sqlite3"),output_root=str(tmp_path/"real_domain_FAKE_ONLY_runs"))
    return auth


@pytest.mark.parametrize("field,bad",[("b0_passed",False),("runner_version","old"),("component_hashes",{}),
    ("primary_process_limit",13),("retry_requires_new_explicit_user_approval",False),("execution_order",[])])
def test_real_authorization_checks_b0_runner_models_and_order_without_launch(tmp_path,field,bad):
    auth=real_test_authorization(tmp_path); auth[field]=bad
    with pytest.raises(AuthorizationError): DevelopmentLedger(Path(auth["ledger_path"]),auth,backend_kind="real_ngspice")


def test_real_ledger_path_output_root_and_order_cannot_be_changed_to_reset_budget(tmp_path):
    auth=real_test_authorization(tmp_path)
    with pytest.raises(AuthorizationError,match="reset"): DevelopmentLedger(tmp_path/"different.sqlite3",auth,backend_kind="real_ngspice")
    ledger=DevelopmentLedger(Path(auth["ledger_path"]),auth,backend_kind="real_ngspice",clock=Clock())
    with pytest.raises(AuthorizationError,match="output root"):
        ledger.reserve(*DEVELOPMENT_ORDER[0],input_hash="a"*64,output_root=tmp_path/"other")
    with pytest.raises(AuthorizationError,match="fixed-order"):
        ledger.reserve("frozen_bounds_midpoint","tt__nominal","op",input_hash="a"*64,output_root=Path(auth["output_root"]))
    assert ledger.totals()["allocated_process_slots"]==0


def test_real_host_io_retry_needs_additional_explicit_per_attempt_approval(tmp_path):
    auth=real_test_authorization(tmp_path)
    ledger=DevelopmentLedger(Path(auth["ledger_path"]),auth,backend_kind="real_ngspice",clock=Clock())
    # Ledger-state test only: NO backend or Popen is called.
    row=ledger.reserve(*DEVELOPMENT_ORDER[0],input_hash="a"*64,output_root=Path(auth["output_root"]))
    ledger.mark_start_intent(row["run_id"]); ledger.mark_started(row["run_id"],123)
    ledger.finish(row["run_id"],process_status="success",returncode=0,process_seconds=.5,confirmed_terminated=True)
    ledger.mark_measurement(row["run_id"],"host_io_error",retryable_host_io=True)
    ledger.halt(f"transient_host_io:{row['run_id']}")
    with pytest.raises(AuthorizationError,match="new explicit"):
        ledger.reserve(*DEVELOPMENT_ORDER[0],input_hash="a"*64,output_root=Path(auth["output_root"]),
            retry_of=row["run_id"],retry_reason="transient_host_io")
    assert ledger.totals()["allocated_process_slots"]==1


def test_all_parent_artifact_hashes_and_candidate_lineage_preserved():
    import hashlib
    lock=json.loads((IDENTITY_DIRECTORY/"parent_records_lock.json").read_text())
    for entry in lock["files"]:
        raw=(ROOT/entry["path"]).read_bytes()
        assert len(raw)==entry["bytes"] and hashlib.sha256(raw).hexdigest()==entry["sha256"]
    assert lock["parent_commit"]=="97af952a17b397982b944d7c1ccacda4ef3a9303"
    assert lock["parent_candidate_benchmark_hash"]=="1cab0f37d40fbcdbfa4c4ccb6ce7d3ce433843afe5989378f6ceea54930dbff9"


def test_missing_handle_on_spawn_interrupt_retains_unknown_start_and_fee(tmp_path):
    ledger,backend,runner,_=runtime(tmp_path)
    original=KeyboardInterrupt("FAKE interruption before handle returned")
    def interrupted(*args): raise original
    backend.start=interrupted
    with pytest.raises(KeyboardInterrupt) as caught: execute(runner,tmp_path)
    assert caught.value is original
    totals=ledger.totals()
    assert totals["has_start_uncertainty"] and totals["has_fee_uncertainty"]
    assert not totals["budget_verified"] and totals["unresolved_reserved_seconds"]==30
    assert original.task9_9_lifecycle["process_seconds"] is None


def test_pid_attribute_failure_after_handle_still_cleans_up(tmp_path,monkeypatch):
    ledger,backend,runner,_,process=lifecycle_runtime(tmp_path)
    class BadPid:
        @property
        def pid(self): raise OSError("FAKE pid access error")
        def terminate(self): return process.terminate()
        def kill(self): return process.kill()
        def wait(self,timeout): return process.wait(timeout)
    old_start=backend.start
    def bad_pid(directory,log): old_start(directory,log); return BadPid()
    backend.start=bad_pid
    with pytest.raises(OSError,match="pid access"): execute(runner,tmp_path)
    assert process.terminated and ledger.totals()["actual_process_calls"]==1
    assert ledger.totals()["actual_process_seconds"]==pytest.approx(.3)


def test_unconfirmed_cleanup_does_not_label_host_elapsed_as_final_fee(tmp_path):
    original=KeyboardInterrupt("FAKE cancel")
    ledger,_,runner,_,_=lifecycle_runtime(tmp_path,original,unconfirmed=True)
    with pytest.raises(KeyboardInterrupt): execute(runner,tmp_path)
    lifecycle=original.task9_9_lifecycle
    assert lifecycle["observed_host_elapsed_seconds"]>0 and lifecycle["process_seconds"] is None
    assert ledger.totals()["has_fee_uncertainty"]
