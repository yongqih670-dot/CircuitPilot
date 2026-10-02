"""Versioned development-only executor with durable, conservative accounting.

No CLI, import-time process launch, or default authorization. Tests inject fake
backends. The frozen budget proposal is read-only, not an approval record.
"""

from __future__ import annotations

from contextlib import contextmanager
from asyncio import CancelledError
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import traceback
from typing import Any, Callable, Mapping
from uuid import uuid4

from circuitpilot.task7_protocol import SEARCH_DIMENSIONS
from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
from circuitpilot.task9_9_accounting import AccountingProtocolError, charges, count, seconds
from circuitpilot.task9_9_evidence import (
    FILE_ROLES, StageAttemptError, generate_candidate_netlist, parse_stage_directory,
)
from circuitpilot.task9_9_evaluator import evaluate_candidate, evaluate_stage
from circuitpilot.task9_9_spec import (
    ROOT, SPEC_DIRECTORY, canonical_parameters, candidate_identity_hash, digest,
    expected_identity, load_requirements,
)

RUNNER_VERSION = "task9_9_development_runner_phase_b_v2"
PLAN_SHA256 = "69e87a142e69fae28068fc36b0fbe0cda1a41d13573d43cfba94f7f030b29c1b"
KNOWN_DEVELOPMENT_PARAMETER_SHA256 = "e718434a0b50bd9c1a0542bf3a43b071a677d50fc9a4613682e466999005fa14"
LEDGER_SCHEMA = "task9_9_sqlite_attempt_ledger_phase_b_v2"
ANALYSES = {"op": (1, 0, 0), "ac": (1, 1, 0), "transient": (0, 0, 1)}
DEVELOPMENT_ORDER = tuple((design, corner, kind)
    for design in ("task9_7_development_best", "frozen_bounds_midpoint")
    for corner in ("tt__nominal", "ff__high_v_low_t") for kind in ANALYSES)


class AuthorizationError(RuntimeError):
    pass


class BudgetStop(RuntimeError):
    pass


class RecoveryRequired(RuntimeError):
    pass


class TransientHostIOError(OSError):
    """Only a positively identified temporary host-I/O fault, not bad data."""


def load_development_plan() -> dict[str, Any]:
    raw = (SPEC_DIRECTORY / "development_simulation_budget.json").read_bytes()
    if sha256(raw).hexdigest() != PLAN_SHA256:
        raise AccountingProtocolError("development proposal bytes changed")
    return json.loads(raw)


def development_designs() -> dict[str, dict[str, float]]:
    old = json.loads((ROOT / "research/sky130/two_stage_ota/task9_6/phase_b_results.json").read_text())
    best = canonical_parameters(old["best_exact_candidate"]["parameters"])
    # Same canonical sorted compact JSON as the historical parameter identity.
    if (digest(best) != KNOWN_DEVELOPMENT_PARAMETER_SHA256
            or old["best_exact_candidate"]["parameter_sha256"] != KNOWN_DEVELOPMENT_PARAMETER_SHA256):
        raise AccountingProtocolError("archived development design identity mismatch")
    midpoint = canonical_parameters({name: (low + high) / 2 for name, low, high, _ in SEARCH_DIMENSIONS})
    return {"task9_7_development_best": best, "frozen_bounds_midpoint": midpoint}


def check_authorization(record: Mapping[str, Any], *, backend_kind: str) -> None:
    plan = load_development_plan()
    schemas = ("task9_9_development_authorization_a1_v1", "task9_9_development_authorization_phase_b_v2") if backend_kind == "fake" else ("task9_9_development_authorization_phase_b_v2",)
    if (record.get("schema_version") not in schemas
            or record.get("approved") is not True
            or record.get("scope") != "development_only"
            or record.get("backend_kind") != backend_kind
            or backend_kind not in ("fake", "real_ngspice")
            or not record.get("approval_id") or not record.get("user_approval_reference")
            or record.get("plan_file_sha256") != PLAN_SHA256
            or record.get("plan_hash") != digest(plan)
            or record.get("candidate_benchmark_hash") != candidate_identity_hash()
            or record.get("executable_hash") != load_requirements()["configuration"]["executable_hash"]):
        raise AuthorizationError("explicit matching development authorization required; proposal is not approval")
    if backend_kind == "real_ngspice":
        if (record.get("runner_version") != RUNNER_VERSION
                or record.get("b0_passed") is not True
                or record.get("component_hashes") != expected_identity()["component_hashes"]
                or record.get("execution_order") != [list(row) for row in DEVELOPMENT_ORDER]
                or not record.get("ledger_path") or not record.get("output_root")
                or record.get("primary_process_limit") != 12
                or record.get("retry_requires_new_explicit_user_approval") is not True):
            raise AuthorizationError("real development requires passed B0, fixed paths/order and current runner/model binding")


def check_budget_limits(plan: Mapping[str, Any], *, process_slots: int, analysis_calls: tuple[int, int, int],
                        charged_seconds: float, pending_seconds: float, elapsed_wall: float,
                        next_kind: str) -> None:
    """Pure pre-start limits check; counts include the next reserved attempt."""
    count(process_slots, "process_slots")
    for value in analysis_calls: count(value, "analysis_calls")
    seconds(charged_seconds); seconds(pending_seconds); seconds(elapsed_wall)
    if process_slots + 1 > plan["maximum_totals"]["processes"]:
        raise BudgetStop("process allocation exhausted")
    for i, field in enumerate(("op_calls", "ac_calls", "transient_calls")):
        if analysis_calls[i] + ANALYSES[next_kind][i] > plan["maximum_totals"][field]:
            raise BudgetStop(f"{field} exhausted")
    timeout = plan["per_process_timeout_seconds"]
    if charged_seconds + pending_seconds + timeout > plan["accumulated_simulator_seconds"]:
        raise BudgetStop("cumulative simulation time/reservation exhausted")
    if elapsed_wall + timeout > plan["wall_clock_seconds"]:
        raise BudgetStop("insufficient wall time for full timeout reservation")


class DevelopmentLedger:
    """SQLite BEGIN IMMEDIATE + FULL durability; append-only hash-chained events.

    Pending/uncertain attempts keep the full reservation and block new starts.
    Actual fee receipts are reconciled once, independently of parsed outputs.
    A not-started attempt has actual calls=0/time=0 but conservatively consumes
    its allocation slot; it never becomes a negative credit or implicit retry.
    """

    def __init__(self, path: Path, authorization: Mapping[str, Any], *, backend_kind: str,
                 clock: Callable[[], float] = time.time):
        check_authorization(authorization, backend_kind=backend_kind)
        self.path, self.clock = path.resolve(), clock
        if backend_kind == "real_ngspice" and self.path != (ROOT / authorization["ledger_path"]).resolve():
            raise AuthorizationError("cannot create a new ledger to reset the approved development budget")
        self.plan, self.authorization = load_development_plan(), dict(authorization)
        self.binding = {"schema": LEDGER_SCHEMA, "runner": RUNNER_VERSION,
            "candidate": candidate_identity_hash(), "plan_file_sha256": PLAN_SHA256,
            "plan_hash": digest(self.plan), "authorization_hash": digest(authorization),
            "backend_kind": backend_kind}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts (run_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, body TEXT NOT NULL, hash TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
            CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        """)
        with self.transaction():
            prior = self._meta("binding")
            if prior is None:
                self._set_meta("binding", self.binding)
                self._set_meta("authorization", self.authorization)
                self._event({"type": "binding", "binding": self.binding, "authorization": self.authorization})
            elif prior != self.binding or self._meta("authorization") != self.authorization:
                raise AccountingProtocolError("ledger identity/plan/authorization binding mismatch")

    def close(self) -> None:
        self.connection.close()

    def _meta(self, key: str) -> Any:
        row = self.connection.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def _set_meta(self, key: str, value: Any) -> None:
        self.connection.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value, sort_keys=True, allow_nan=False)))

    def _event(self, body: dict[str, Any]) -> None:
        previous = self.connection.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        body = {**body, "previous": previous[0] if previous else None}
        self.connection.execute("INSERT INTO events(body,hash) VALUES (?,?)", (json.dumps(body, sort_keys=True, allow_nan=False), digest(body)))

    def _save(self, attempt: dict[str, Any], event: str) -> None:
        self.connection.execute("INSERT OR REPLACE INTO attempts VALUES (?,?)",
            (attempt["run_id"], json.dumps(attempt, sort_keys=True, allow_nan=False)))
        self._event({"type": event, "attempt": attempt})

    def _all(self) -> list[dict[str, Any]]:
        return [json.loads(row[0]) for row in self.connection.execute("SELECT payload FROM attempts ORDER BY rowid")]

    def _audit(self) -> None:
        previous, snapshots, binding, authorization = None, {}, None, None
        first_started, stop = None, None
        for row in self.connection.execute("SELECT body,hash FROM events ORDER BY seq"):
            body = json.loads(row[0])
            if body.get("previous") != previous or digest(body) != row[1]:
                raise AccountingProtocolError("ledger event chain corrupt")
            previous = row[1]
            if "attempt" in body:
                snapshots[body["attempt"]["run_id"]] = body["attempt"]
            if body["type"] == "binding":
                binding, authorization = body["binding"], body["authorization"]
            if body["type"] == "first_started": first_started = body["time"]
            if body["type"] == "halt": stop = body["reason"]
        if snapshots != {row["run_id"]: row for row in self._all()}:
            raise AccountingProtocolError("ledger rows differ from append-only events")
        if (binding != self._meta("binding") or authorization != self._meta("authorization")
                or first_started != self._meta("first_started") or stop != self._meta("halt")):
            raise AccountingProtocolError("ledger metadata differs from events")
        for row in snapshots.values():
            if row["state"] == "finished": charges(row)

    @contextmanager
    def transaction(self):
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._audit()
            yield
            self.connection.execute("COMMIT")
        except BaseException as exc:
            self.connection.execute("ROLLBACK")
            if isinstance(exc, AccountingProtocolError):
                self.halt(f"accounting_protocol_error: {exc}")
            raise

    def halt(self, reason: str) -> None:
        # Also usable when the audit itself failed; do not clear corrupt rows.
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._set_meta("halt", reason)
            self._event({"type": "halt", "reason": reason})
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def receipt(self, run_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT payload FROM attempts WHERE run_id=?", (run_id,)).fetchone()
        if not row: raise AccountingProtocolError("unknown run_id")
        return json.loads(row[0])

    def reserve(self, design_id: str, corner_id: str, kind: str, *, input_hash: str,
                output_root: Path, retry_of: str | None = None, retry_reason: str | None = None,
                retry_approval: Mapping[str, Any] | None = None) -> dict[str, Any]:
        check_authorization(self.authorization, backend_kind=self.binding["backend_kind"])
        designs = development_designs()
        if design_id not in designs or corner_id not in self.plan["corners"] or kind not in ANALYSES:
            raise AuthorizationError("case outside the two-design/four-corner development scope")
        if not isinstance(input_hash, str) or not re_full_hash(input_hash):
            raise AccountingProtocolError("input hash must be SHA256")
        real = self.binding["backend_kind"] == "real_ngspice"
        if real and output_root.resolve() != (ROOT / self.authorization["output_root"]).resolve():
            raise AuthorizationError("output root differs from the single approved execution root")
        with self.transaction():
            if digest(self.plan) != self.binding["plan_hash"]:
                raise AccountingProtocolError("in-memory plan differs from frozen proposal")
            now = seconds(self.clock(), "wall_clock")
            halt = self._meta("halt")
            allowed_retry = retry_of and halt == f"transient_host_io:{retry_of}"
            if halt and not allowed_retry: raise RecoveryRequired(f"ledger halted: {halt}")
            rows = self._all()
            if any(row["state"] != "finished" for row in rows):
                raise RecoveryRequired("unresolved old attempt: retain reservation, do not launch")
            for row in rows:
                recovered = any(child["retry_of"] == row["run_id"] and child["measurement_status"] == "valid" for child in rows)
                if row["measurement_status"] != "valid" and not recovered and not (allowed_retry and row["run_id"] == retry_of):
                    raise RecoveryRequired("finished process has unresolved/invalid measurement; do not launch")
            first = self._meta("first_started")
            if first is not None and (now < first or now - first >= self.plan["wall_clock_seconds"]):
                raise BudgetStop("wall clock limit/regression")
            if retry_of:
                old = self.receipt(retry_of)
                if real and (not retry_approval or retry_approval.get("approved") is not True
                        or retry_approval.get("run_id") != retry_of
                        or retry_approval.get("authorization_hash") != self.binding["authorization_hash"]
                        or not retry_approval.get("user_approval_reference")):
                    raise AuthorizationError("host-I/O reserve needs new explicit per-attempt user approval; report and wait")
                if (retry_reason != "transient_host_io" or old.get("retryable_host_io") is not True
                        or old["retry_of"] is not None or old["process_status"] != "success"
                        or old["measurement_status"] != "host_io_error"
                        or (old["design_id"], old["corner_id"], old["kind"], old["input_hash"]) !=
                           (design_id, corner_id, kind, input_hash)
                        or any(row["retry_of"] == retry_of for row in rows)):
                    raise AuthorizationError("only one explicit identical confirmed host-I/O retry is allowed")
                retries = [row for row in rows if row["retry_of"]]
                if kind not in ("op", "ac") or len(retries) >= 2 or any(row["kind"] == kind for row in retries):
                    raise BudgetStop("nontransferable retry allocation exhausted")
            elif any((row["design_id"], row["corner_id"], row["kind"]) == (design_id, corner_id, kind) for row in rows):
                raise AuthorizationError("primary already reserved; no implicit/automatic retry")
            if real and not retry_of:
                primary_count = sum(row["retry_of"] is None for row in rows)
                if primary_count >= 12 or (design_id, corner_id, kind) != DEVELOPMENT_ORDER[primary_count]:
                    raise AuthorizationError("only the next of the twelve fixed-order primary attempts is authorized")
            analysis = ANALYSES[kind]
            timeout = self.plan["per_process_timeout_seconds"]
            check_budget_limits(self.plan, process_slots=len(rows),
                analysis_calls=tuple(sum(row["allocated_analyses"][i] for row in rows) for i in range(3)),
                charged_seconds=sum(row["process_seconds"] for row in rows if row["state"] == "finished"),
                pending_seconds=sum(row["reserved_seconds"] for row in rows if row["state"] != "finished"),
                elapsed_wall=0 if first is None else now-first, next_kind=kind)
            run_id = uuid4().hex
            root = output_root.resolve()
            directory = root / run_id
            attempt = {"run_id": run_id, "state": "reserved", "design_id": design_id,
                "parameter_hash": digest(designs[design_id]), "candidate_benchmark_hash": self.binding["candidate"],
                "plan_hash": self.binding["plan_hash"], "authorization_hash": self.binding["authorization_hash"],
                "corner_id": corner_id, "kind": kind, "input_hash": input_hash,
                "output_directory": str(directory), "reserved_at": now, "reserved_seconds": timeout,
                "allocated_analyses": analysis, "retry_of": retry_of, "retry_reason": retry_reason,
                "retry_approval": dict(retry_approval) if retry_approval else None,
                "process_status": "unconfirmed", "measurement_status": "not_measured"}
            self._save(attempt, "reserved_before_start")
            if allowed_retry:
                self._set_meta("halt", None)
                self._event({"type": "halt", "reason": None})
        # A crash/IO error here leaves the durable reservation, never a release.
        directory.mkdir(parents=True, exist_ok=False)
        return attempt

    def mark_start_intent(self, run_id: str) -> None:
        check_authorization(self.authorization, backend_kind=self.binding["backend_kind"])
        with self.transaction():
            if self._meta("halt"): raise RecoveryRequired("halted before spawn")
            row = self.receipt(run_id)
            if row["state"] != "reserved": raise AccountingProtocolError("duplicate start intent")
            now = seconds(self.clock(), "start_time")
            first = self._meta("first_started")
            if first is not None and (now < first or now - first + row["reserved_seconds"] > self.plan["wall_clock_seconds"]):
                raise BudgetStop("wall time exhausted before start")
            row.update(state="start_intent", start_time=now)
            if first is None:
                self._set_meta("first_started", now)
                self._event({"type": "first_started", "time": now})
            self._save(row, "start_intent_before_spawn")

    def mark_started(self, run_id: str, pid: int) -> None:
        count(pid, "pid")
        with self.transaction():
            row = self.receipt(run_id)
            if row["state"] != "start_intent": raise AccountingProtocolError("started without durable intent")
            row.update(state="started", pid=pid)
            self._save(row, "started")

    def finish(self, run_id: str, *, process_status: str, returncode: int | None,
               process_seconds: float, confirmed_terminated: bool) -> dict[str, Any]:
        try:
            elapsed = seconds(process_seconds)
        except AccountingProtocolError as exc:
            self.halt(str(exc)); raise
        with self.transaction():
            row = self.receipt(run_id)
            if confirmed_terminated is not True:
                raise RecoveryRequired("old process state unknown; cannot release reservation")
            if process_status not in ("success", "failed", "timeout", "interrupted", "not_started"):
                raise AccountingProtocolError("unknown terminal process state")
            if (returncode is not None and type(returncode) is not int) or (process_status == "success" and returncode != 0):
                raise AccountingProtocolError("invalid return code/status")
            if process_status == "not_started" and elapsed != 0:
                raise AccountingProtocolError("unstarted process cannot consume actual time")
            terminal = {"process_status": process_status, "returncode": returncode,
                "process_calls": 0 if process_status == "not_started" else 1, "process_seconds": elapsed}
            if row["state"] == "finished":
                if any(row[key] != value for key, value in terminal.items()):
                    raise AccountingProtocolError("conflicting duplicate reconciliation")
                return row
            if row["state"] == "reserved" and process_status != "not_started":
                raise AccountingProtocolError("no durable start intent exists")
            if row.get("pid") and process_status == "not_started":
                raise AccountingProtocolError("started PID cannot be declared not_started")
            row.update(terminal, state="finished", confirmed_terminated=True, fee_uncertain=False,
                time_charge_basis="observed_elapsed", cost_status="confirmed")
            self._save(row, "finished_charge_once")
            if elapsed > row["reserved_seconds"]:
                self._set_meta("halt", "process exceeded timeout reservation")
                self._event({"type": "halt", "reason": "process exceeded timeout reservation"})
            return row

    def mark_measurement(self, run_id: str, status: str, *, retryable_host_io: bool = False,
                         manifest: Mapping[str, str] | None = None) -> None:
        with self.transaction():
            row = self.receipt(run_id)
            if row["state"] != "finished": raise AccountingProtocolError("measurement before cost reconciliation")
            if retryable_host_io and (status != "host_io_error" or row["process_status"] != "success"):
                raise AccountingProtocolError("invalid retry classification")
            row.update(measurement_status=status, retryable_host_io=retryable_host_io, file_hashes=dict(manifest or {}))
            self._save(row, "measurement_recorded_separately")

    def verify_records(self, records: list[Mapping[str, Any]], parameter_hash: str,
                       candidate_hash: str) -> None:
        with self.transaction():
            if candidate_hash != self.binding["candidate"]:
                raise AccountingProtocolError("candidate accounting identity mismatch")
            expected = [row for row in self._all() if row["parameter_hash"] == parameter_hash]
            if any(row["state"] != "finished" for row in expected):
                raise AccountingProtocolError("unresolved candidate charge cannot be scored")
            ids = [row.get("run_id") for row in records]
            if len(set(ids)) != len(ids) or set(ids) != {row["run_id"] for row in expected}:
                raise AccountingProtocolError("ledger coverage mismatch: omitted/duplicated/unrecognized attempt")
            for record in records:
                row = self.receipt(record["run_id"])
                if (charges(record) != charges(row) or record.get("process_status") != row["process_status"]
                        or record.get("returncode") != row["returncode"]
                        or record.get("ledger_id") != str(self.path)):
                    raise AccountingProtocolError("transmitted charge differs from authoritative ledger receipt")

    def assert_source_kind(self, source_kind: str) -> None:
        if source_kind != self.binding["backend_kind"]:
            raise AccountingProtocolError("fake ledger cannot certify real-ngspice evidence")

    def totals(self) -> dict[str, Any]:
        with self.transaction():
            rows = self._all()
            finished = [row for row in rows if row["state"] == "finished"]
            return {"allocated_process_slots": len(rows), "actual_process_calls": sum(row["process_calls"] for row in finished),
                "actual_process_seconds": sum(row["process_seconds"] for row in finished),
                "reconciled_process_calls": sum(row["process_calls"] for row in finished),
                "observed_started_processes": sum(row.get("process_calls", 0) if row["state"] == "finished" else
                    int(bool(row.get("pid") or row.get("lifecycle", {}).get("start_observed"))) for row in rows),
                "budget_verified": all(row["state"] == "finished" for row in rows),
                "has_fee_uncertainty": any(row["state"] != "finished" for row in rows),
                "known_elapsed_seconds_is_total": all(row["state"] == "finished" for row in rows),
                "has_start_uncertainty": any(row["state"] in ("start_intent", "unresolved") and
                    not row.get("pid") and not row.get("lifecycle", {}).get("start_observed") for row in rows),
                "unresolved_reserved_seconds": sum(row["reserved_seconds"] for row in rows if row["state"] != "finished"),
                "allocated_analysis_calls": {name: sum(row["allocated_analyses"][i] for row in rows)
                    for i, name in enumerate(("op_calls", "ac_calls", "transient_calls"))},
                "retries": sum(row["retry_of"] is not None for row in rows),
                "halt_reason": self._meta("halt")}

    def record_lifecycle(self, run_id: str, lifecycle: Mapping[str, Any]) -> None:
        """Append facts after cleanup, independently of initial PID persistence."""
        with self.transaction():
            row = self.receipt(run_id)
            if row.get("lifecycle") not in (None, dict(lifecycle)):
                raise AccountingProtocolError("conflicting lifecycle evidence")
            row["lifecycle"] = dict(lifecycle)
            if row["state"] != "finished":
                row.update(state="unresolved", fee_uncertain=True, cost_status="unresolved")
            self._save(row, "lifecycle_evidence")

    def recover(self, run_id: str, observer: Callable[[Mapping[str, Any]], Mapping[str, Any] | None]) -> dict[str, Any]:
        """Trusted host observer only; never infer death from absent data files.

        Unknown state/time retains the reservation AND fee uncertainty. Thirty
        seconds is an allocation hold, not measured runtime or an upper bound
        after a hard parent exit. Such a budget cannot be certified or resumed.
        Replaying the same observation is idempotent; a conflicting one halts.
        Recovery does not itself clear a stop or authorize subsequent processes.
        """
        row = self.receipt(run_id)
        observed = observer(row)
        if (not observed or observed.get("confirmed_terminated") is not True
                or observed.get("run_id") != run_id or observed.get("pid") != row.get("pid")
                or not observed.get("evidence_reference")):
            raise RecoveryRequired("unconfirmed old process; reservation retained")
        elapsed = observed.get("process_seconds")
        if elapsed is None:
            with self.transaction():
                current = self.receipt(run_id)
                if current["state"] == "finished":
                    raise AccountingProtocolError("unknown recovery time cannot overwrite a confirmed receipt")
                proof = {**dict(observed), "time_charge_basis": "unknown_not_bounded_by_reservation"}
                if current.get("recovery_proof") not in (None, proof):
                    raise AccountingProtocolError("conflicting recovery evidence")
                current.update(state="unresolved", recovery_proof=proof, fee_uncertain=True,
                    termination_confirmed=True, cost_status="unresolved", process_seconds=None,
                    time_charge_basis="unknown_not_bounded_by_reservation")
                self._save(current, "recovery_runtime_unknown")
                self._set_meta("halt", "recovery runtime unknown; budget not verified")
                self._event({"type": "halt", "reason": "recovery runtime unknown; budget not verified"})
            return self.receipt(run_id)
        receipt = self.finish(run_id, process_status=observed["process_status"], returncode=observed.get("returncode"),
            process_seconds=elapsed, confirmed_terminated=True)
        with self.transaction():
            current = self.receipt(run_id)
            proof = {**dict(observed), "time_charge_basis": "observed_elapsed"}
            previous = current.get("recovery_proof")
            if previous not in (None, proof) and previous.get("process_seconds") is not None:
                raise AccountingProtocolError("conflicting recovery evidence")
            if previous and previous.get("process_seconds") is None:
                current["previous_unknown_recovery_proof"] = previous
            current["recovery_proof"] = proof
            self._save(current, "recovery_evidence")
        return self.receipt(receipt["run_id"])


def re_full_hash(value: str) -> bool:
    return len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


class RealNgspiceBackend:
    """Only reachable with a separate explicitly approved real authorization.

    No version subprocess. Only hashes the already-frozen executable bytes.
    stdout/stderr go to this unique attempt's log; no inherited old output.
    """
    kind = "real_ngspice"

    def __init__(self, executable: Path, authorization: Mapping[str, Any] | None = None):
        self.executable, self.authorization = executable, dict(authorization or {})

    def validate(self) -> None:
        check_authorization(self.authorization, backend_kind=self.kind)
        if sha256(self.executable.read_bytes()).hexdigest() != load_requirements()["configuration"]["executable_hash"]:
            raise AuthorizationError("executable does not match candidate identity")

    def start(self, directory: Path, log: Any):
        self.validate()
        return subprocess.Popen([str(self.executable), "-b", "circuit.cir"], cwd=directory,
            stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def exception_record(exc: BaseException) -> dict[str, Any]:
    return {"type": type(exc).__name__, "message": str(exc),
        "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))}


def cleanup_started_process(process: Any) -> dict[str, Any]:
    """No ledger/filesystem dependency. Two bounded waits; preserve all errors."""
    result: dict[str, Any] = {"confirmed_terminated": False, "returncode": None, "actions": []}
    for action in ("terminate", "wait_after_terminate", "kill", "wait_after_kill"):
        try:
            if action.startswith("wait"):
                code = process.wait(timeout=1)
                if type(code) is not int:
                    raise RuntimeError("wait returned no confirmed integer exit code")
                result["actions"].append({"action": action, "status": "success", "returncode": code})
                result.update(confirmed_terminated=True, returncode=code)
                break
            getattr(process, action)()
            result["actions"].append({"action": action, "status": "success"})
        except BaseException as exc:
            # Even a second interrupt during cleanup must not hide the first.
            result["actions"].append({"action": action, "status": "error", "error": exception_record(exc)})
    return result


class DevelopmentRunner:
    def __init__(self, ledger: DevelopmentLedger, backend: Any, *, clock: Callable[[], float] = time.monotonic):
        check_authorization(ledger.authorization, backend_kind=backend.kind)
        if backend.kind == "real_ngspice" and digest(backend.authorization) != digest(ledger.authorization):
            raise AuthorizationError("backend and ledger must bind the same independent authorization record")
        self.ledger, self.backend, self.clock = ledger, backend, clock

    def _record_exception_cleanup(self, attempt: Mapping[str, Any], directory: Path,
                                  original: BaseException, cleanup: Mapping[str, Any],
                                  started: float, process_status: str, *, start_observed: bool = True) -> dict[str, Any]:
        """Best-effort audit AFTER cleanup. Never mask the original exception."""
        lifecycle = {"run_id": attempt["run_id"], "start_observed": start_observed,
            "primary_exception": exception_record(original), "cleanup": dict(cleanup),
            "secondary_errors": [], "process_seconds": None, "ledger_cost_reconciled": False}
        try:
            lifecycle["observed_host_elapsed_seconds"] = seconds(self.clock() - started)
            if process_status == "not_started":
                lifecycle["process_seconds"] = 0.
            elif cleanup["confirmed_terminated"] and start_observed:
                lifecycle["process_seconds"] = lifecycle["observed_host_elapsed_seconds"]
        except BaseException as exc:
            lifecycle["secondary_errors"].append({"operation": "elapsed_time", "error": exception_record(exc)})
        if cleanup["confirmed_terminated"] and lifecycle["process_seconds"] is not None:
            try:
                self.ledger.finish(attempt["run_id"], process_status=process_status,
                    returncode=cleanup["returncode"], process_seconds=lifecycle["process_seconds"],
                    confirmed_terminated=True)
                lifecycle["ledger_cost_reconciled"] = True
            except BaseException as exc:
                lifecycle["secondary_errors"].append({"operation": "finish_ledger", "error": exception_record(exc)})
        try:
            self.ledger.halt("execution exception; cleanup confirmed" if cleanup["confirmed_terminated"]
                else "termination unconfirmed; reservation and fee uncertainty retained")
        except BaseException as exc:
            lifecycle["secondary_errors"].append({"operation": "halt_ledger", "error": exception_record(exc)})
        try:
            self.ledger.record_lifecycle(attempt["run_id"], lifecycle)
        except BaseException as exc:
            lifecycle["secondary_errors"].append({"operation": "lifecycle_ledger", "error": exception_record(exc)})
        try:
            with (directory / "lifecycle_exception.json").open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(lifecycle, sort_keys=True, indent=2, allow_nan=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException as exc:
            lifecycle["secondary_errors"].append({"operation": "lifecycle_file", "error": exception_record(exc)})
        original.task9_9_lifecycle = lifecycle
        if hasattr(original, "add_note"):
            original.add_note(f"Task 9.9 run={attempt['run_id']}; cleanup confirmed={cleanup['confirmed_terminated']}; "
                f"ledger reconciled={lifecycle['ledger_cost_reconciled']}; secondary errors={len(lifecycle['secondary_errors'])}")
        return lifecycle

    def execute(self, design_id: str, corner_id: str, kind: str, *, base_config: Any,
                include_paths: tuple[str, str, str], output_root: Path,
                retry_of: str | None = None, retry_reason: str | None = None,
                retry_approval: Mapping[str, Any] | None = None,
                parser: Callable[..., dict[str, Any]] = parse_stage_directory) -> dict[str, Any]:
        check_authorization(self.ledger.authorization, backend_kind=self.backend.kind)
        self.backend.validate()
        frozen = load_experiment_config_frozen()
        if base_config.to_dict() != frozen.to_dict():
            raise AuthorizationError("development config differs from frozen circuit")
        if self.backend.kind == "real_ngspice":
            validate_real_model_inputs(base_config, corner_id, include_paths)
        params = development_designs()[design_id]
        # Directory-independent command manifest, then exact per-run netlist.
        template = generate_candidate_netlist(kind, base_config=base_config, corner_id=corner_id,
            parameters=params, include_paths=include_paths, output_directory=".")
        attempt = self.ledger.reserve(design_id, corner_id, kind, input_hash=sha256(template.encode()).hexdigest(),
            output_root=output_root, retry_of=retry_of, retry_reason=retry_reason, retry_approval=retry_approval)
        directory = Path(attempt["output_directory"])
        netlist = generate_candidate_netlist(kind, base_config=base_config, corner_id=corner_id,
            parameters=params, include_paths=include_paths, output_directory=".")
        (directory / "circuit.cir").write_text(netlist, encoding="utf-8")
        self.ledger.mark_start_intent(attempt["run_id"])
        started = self.clock()
        receipt = None
        with (directory / "ngspice.log").open("wb") as log:
            # Spawn/handle assignment, PID persistence and all waits share one
            # guard. Cleanup never waits for a ledger write to succeed first.
            process = None
            try:
                process = self.backend.start(directory, log)
                self.ledger.mark_started(attempt["run_id"], process.pid)
                remaining = self.ledger.plan["per_process_timeout_seconds"] - (self.clock() - started)
                if remaining <= 0: raise subprocess.TimeoutExpired("ngspice", 0)
                returncode = process.wait(timeout=remaining)
                if type(returncode) is not int:
                    raise RuntimeError("wait did not confirm an integer process exit code")
                status = "success" if returncode == 0 else "failed"
            except subprocess.TimeoutExpired as exc:
                if process is None:
                    self._record_exception_cleanup(attempt, directory, exc,
                        {"confirmed_terminated": False, "returncode": None, "actions": [], "reason": "no returned process handle"},
                        started, "failed", start_observed=False)
                    raise
                cleanup = cleanup_started_process(process)
                lifecycle = self._record_exception_cleanup(attempt, directory, exc, cleanup, started, "timeout")
                if not cleanup["confirmed_terminated"] or not lifecycle["ledger_cost_reconciled"]:
                    raise RecoveryRequired("cannot confirm terminated process and exact fee; no restart") from exc
                receipt = self.ledger.receipt(attempt["run_id"])
                returncode = cleanup["returncode"]
                status = "timeout"
            except BaseException as exc:
                if process is None:
                    known_unstarted = isinstance(exc, OSError)
                    self._record_exception_cleanup(attempt, directory, exc,
                        {"confirmed_terminated": known_unstarted, "not_started_confirmed": known_unstarted,
                         "returncode": None, "actions": [], "reason": "no returned process handle"},
                        started, "not_started" if known_unstarted else "interrupted", start_observed=False)
                    raise
                cleanup = cleanup_started_process(process)
                self._record_exception_cleanup(attempt, directory, exc, cleanup, started,
                    "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit, CancelledError)) else "failed")
                raise
        if receipt is None:
            receipt = self.ledger.finish(attempt["run_id"], process_status=status, returncode=returncode,
                process_seconds=self.clock() - started, confirmed_terminated=True)
        files = {"circuit.cir", "ngspice.log", *FILE_ROLES[kind].values()}
        hashes = {name: sha256((directory / name).read_bytes()).hexdigest()
                  for name in files if (directory / name).is_file()}
        (directory / "raw_manifest.json").write_text(json.dumps({"run_id": attempt["run_id"],
            "receipt": receipt, "file_hashes": hashes}, sort_keys=True, indent=2), encoding="utf-8")
        try:
            measured = parser(directory, kind=kind, corner_id=corner_id, parameters=params,
                base_config=base_config, run_id=attempt["run_id"], expected_file_hashes=hashes,
                process_status=status, returncode=returncode, process_seconds=receipt["process_seconds"])
        except StageAttemptError as exc:
            measured = exc.attempt
        except TransientHostIOError:
            self.ledger.mark_measurement(attempt["run_id"], "host_io_error", retryable_host_io=True, manifest=hashes)
            self.ledger.halt(f"transient_host_io:{attempt['run_id']}")
            raise
        except BaseException:
            self.ledger.mark_measurement(attempt["run_id"], "parser_exception", manifest=hashes)
            self.ledger.halt("unexpected parser exception; charged raw evidence preserved")
            raise
        measured.update(ledger_id=str(self.ledger.path))
        try:
            if (charges(measured) != charges(receipt) or measured.get("run_id") != receipt["run_id"]
                    or measured.get("process_status") != receipt["process_status"]
                    or measured.get("returncode") != receipt["returncode"]):
                raise AccountingProtocolError("parser changed authoritative attempt charges/status")
        except AccountingProtocolError as exc:
            self.ledger.mark_measurement(attempt["run_id"], "accounting_protocol_error", manifest=hashes)
            self.ledger.halt(str(exc)); raise
        evaluated = evaluate_stage(measured, corner_id=corner_id, kind=kind, parameter_hash=digest(params))
        self.ledger.mark_measurement(attempt["run_id"], evaluated["evaluation_status"], manifest=hashes)
        if evaluated["evaluation_status"] != "valid":
            self.ledger.halt(f"development stop: {evaluated['evaluation_status']}")
        return measured

    def evaluate_development(self, design_id: str, stages: list[Mapping[str, Any]]) -> dict[str, Any]:
        params = development_designs()[design_id]
        by_corner: dict[str, Any] = {}
        if len({stage.get("run_id") for stage in stages}) != len(stages):
            self.ledger.halt("duplicate stage supplied to development evaluation")
            raise AccountingProtocolError("duplicate attempt in development evaluation")
        for stage in stages:
            corner = by_corner.setdefault(stage["corner_id"], {"corner_id": stage["corner_id"], "stages": {}})
            corner["stages"][stage["stage"]] = stage
        latest = [stage for row in by_corner.values() for stage in row["stages"].values()]
        supplied = {stage["run_id"] for stage in latest}
        # Recover costs of failed/superseded attempts from the authority itself,
        # not from a caller inventing a fake measurement for the earlier run.
        additional = [{**row, "ledger_id": str(self.ledger.path)} for row in self.ledger._all()
            if row["parameter_hash"] == digest(params) and row["run_id"] not in supplied]
        accounting_records = latest + additional
        bundle = {"identity": expected_identity(), "parameters": params, "mode": "full", "data_tier": "development",
            "source_kind": self.backend.kind if self.backend.kind == "real_ngspice" else "synthetic",
            "termination_reason": "development_subset", "corners": list(by_corner.values()), "additional_attempts": additional}
        # Fake runs still verify their ledger; never masquerade as real data.
        self.ledger.verify_records(accounting_records, digest(params), candidate_identity_hash())
        result = evaluate_candidate(bundle, accounting_authority=self.ledger)
        required = {(corner, kind) for corner in self.ledger.plan["corners"] for kind in ANALYSES}
        observed = {(s["corner_id"], s["stage"]) for s in stages}
        invalid = result["evaluation_status"] != "valid"
        result["development_execution_status"] = "stopped_invalid" if invalid else "subset_complete" if observed == required else "subset_partial"
        result["intentionally_not_scheduled_corners"] = [c for c in CANONICAL_CORNER_ORDER if c not in self.ledger.plan["corners"]]
        result["scheduled_missing_analyses"] = sorted(required - observed)
        result["billing_attempts"] = [{key: row.get(key) for key in ("run_id", "process_status", "measurement_status",
            "process_calls", "process_seconds", "retry_of")} for row in self.ledger._all() if row["parameter_hash"] == digest(params)]
        result["full_pvt_complete"] = False
        result["independent_witness"] = False
        return result

    def development_status(self) -> dict[str, Any]:
        totals = self.ledger.totals()
        rows = self.ledger._all()
        required = {(design, corner, kind) for design in development_designs()
            for corner in self.ledger.plan["corners"] for kind in ANALYSES}
        valid = {(row["design_id"], row["corner_id"], row["kind"]) for row in rows
            if row["state"] == "finished" and row["measurement_status"] == "valid"}
        return {"development_execution_status": "stopped" if totals["halt_reason"] else "subset_complete" if valid == required else "subset_partial",
            "planned_corner_evaluations": 4, "planned_primary_processes": 12,
            "scheduled_unfinished_analyses": sorted(required - valid), "ledger_totals": totals,
            "benchmark_coverage_status": "partial", "benchmark_feasibility_status": "undetermined",
            "full_pvt_complete": False, "independent_witness": False, "task10_gate": "BLOCKED"}


def load_experiment_config_frozen():
    from circuitpilot.experiments.config import load_experiment_config
    return load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml").circuit_config


def validate_real_model_inputs(config: Any, corner_id: str, include_paths: tuple[str, str, str]) -> None:
    from circuitpilot.experiments.config import load_experiment_config
    from circuitpilot.task7_protocol import TASK7_COMPONENT_HASHES, task7_component_hashes
    from circuitpilot.task9_protocol import CORNER_BY_ID
    frozen = load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml")
    if task7_component_hashes(frozen) != TASK7_COMPONENT_HASHES or len(include_paths) != 3:
        raise AuthorizationError("frozen model/component identity differs")
    process = CORNER_BY_ID[corner_id].process_corner
    primitive = config.model.pdk_root / "libs.ref/sky130_fd_pr/spice"
    sources = (config.model.invariant_path, primitive / f"sky130_fd_pr__nfet_01v8__{process}.corner.spice",
        primitive / f"sky130_fd_pr__pfet_01v8__{process}.corner.spice")
    for name, source in zip(include_paths, sources):
        actual = Path(name)
        if not actual.is_file() or actual.read_bytes() != source.read_bytes():
            raise AuthorizationError("model include differs from frozen source")
        if source.suffixes[-2:] == [".corner", ".spice"]:
            pm3 = source.with_name(source.name.replace(".corner.spice", ".pm3.spice"))
            included_pm3 = actual.with_name(pm3.name)
            if not included_pm3.is_file() or included_pm3.read_bytes() != pm3.read_bytes():
                raise AuthorizationError("included pm3 differs from frozen source")
