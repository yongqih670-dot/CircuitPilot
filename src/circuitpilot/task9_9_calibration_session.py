"""Isolated, serial calibration adapter and durable reservations. Never opens B1's ledger.

The outer implementation/final-freeze identity is distinct from the pinned A/B0 engine
identity. Parsers return an event and evidence, never authority for costs or continuation.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import base64
import errno
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import time
from typing import Callable, Mapping
from uuid import uuid4

from circuitpilot.task9_9_accounting import count, seconds
from circuitpilot.task9_9_calibration_protocol import LOCAL_GATES, Policy, ProtocolError, decide
from circuitpilot.task9_9_development_runner import cleanup_started_process, exception_record
from circuitpilot.task9_9_spec import digest

VERSION = "task9_9_calibration_session_v2"


def host_identity():
    """Do not use platform.platform()/machine(): Windows fallbacks may spawn cmd/ver."""
    return {"os_name": os.name, "sys_platform": sys.platform,
            "windows_version": list(sys.getwindowsversion()) if hasattr(sys, "getwindowsversion") else None,
            "process_architecture": os.environ.get("PROCESSOR_ARCHITECTURE"),
            "pointer_bits": struct.calcsize("P")*8, "byteorder": sys.byteorder,
            "runtime_environment": {k: os.environ.get(k) for k in
                ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "PYTHONHASHSEED", "TZ")}}


def json_safe(value):
    if isinstance(value, bytes): return {"__bytes_base64__": base64.b64encode(value).decode()}
    if isinstance(value, dict): return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)): return [json_safe(v) for v in value]
    return value


@dataclass(frozen=True)
class Item:
    evaluation_id: str
    candidate_id: str
    parameter_hash: str
    corner_id: str
    analysis: str
    cohort: str
    policy: Policy

    def __post_init__(self):
        if not all(isinstance(x, str) and x for x in
                   (self.evaluation_id, self.candidate_id, self.parameter_hash, self.corner_id, self.cohort)):
            raise ProtocolError("explicit evaluation/candidate/parameter/corner/cohort identities required")
        if self.analysis not in {"op", "ac", "transient"}:
            raise ProtocolError("invalid analysis")


def analysis_charge(kind):
    return {"op": int(kind in {"op", "ac"}),
            "ac": int(kind == "ac"), "transient": int(kind == "transient")}


def check_authorization(auth: Mapping, binding: Mapping, source_kind: str):
    if auth.get("binding") != dict(binding) or auth.get("status") != "approved":
        raise ProtocolError("explicit identity/plan/path-bound authorization required")
    if source_kind == "real_ngspice":
        if auth.get("real_simulation_authorized") is not True or auth.get("final_definition_approved") is not True:
            raise ProtocolError("real execution requires separate final-definition and budget approval")
        final_hash = binding.get("final_benchmark_hash")
        if not isinstance(final_hash, str) or len(final_hash) != 64 or any(c not in "0123456789abcdef" for c in final_hash):
            raise ProtocolError("approved final frozen identity required; candidate hash is not final freeze")
        if auth.get("approval_record_id") is None:
            raise ProtocolError("independent approval record required")
    elif source_kind != "synthetic_mock" or auth.get("synthetic_test_authorized") is not True:
        raise ProtocolError("unsupported backend / no mock authorization")


class Ledger:
    """Serial SQLite BEGIN IMMEDIATE reservation; slots never refunded by failed/unstarted attempts.

    Hard-exit reserved/started rows are unresolved. No guessed 30 s cost, no automatic
    PID recovery, release, reset, or resume. A new approved session cannot inherit B1 costs.
    """
    def __init__(self, path: Path, output_root: Path, *, binding: dict, auth: dict,
                 budget: dict, source_kind="synthetic_mock", wall_clock=time.time):
        self.path, self.root = Path(path).resolve(), Path(output_root).resolve()
        self.binding, self.auth, self.budget, self.source_kind = dict(binding), dict(auth), budget, source_kind
        self.wall_clock = wall_clock
        check_authorization(auth, binding, source_kind)
        if binding.get("ledger_path") != str(self.path) or binding.get("output_root") != str(self.root):
            raise ProtocolError("fixed ledger and output root binding required")
        if "phase_b" in self.path.parts or "phase_b" in self.root.parts:
            raise ProtocolError("B1 paths are forbidden")
        self._validate_budget()
        if self.path == self.root or self.path in self.root.parents:
            raise ProtocolError("ledger must not be an output directory")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        fresh = not self.path.exists()
        self.db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.db.execute("PRAGMA synchronous=FULL")
        if fresh:
            with self.transaction():
                self.db.execute("CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT)")
                self.db.execute("CREATE TABLE attempts (run_id TEXT PRIMARY KEY, payload TEXT)")
                self.db.execute("CREATE TABLE links (id INTEGER PRIMARY KEY, payload TEXT)")
                self.db.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT, hash TEXT)")
                meta = {"version": VERSION, "binding": binding, "auth_hash": digest(auth), "budget": budget,
                        "source_kind": source_kind, "started_wall": wall_clock(), "state": "active",
                        "cohort_lifecycles": {}, "global_lifecycle": {"status": "active", "ended_wall": None}}
                self.db.execute("INSERT INTO meta VALUES(1,?)", (json.dumps(meta),))
                self._event("created", meta)
        self.audit()

    def _validate_budget(self):
        for group in [self.budget, *self.budget["cohorts"].values()]:
            for k in ("main_processes", "retry_processes", "op", "ac", "transient"):
                count(group[k], k)
            for k in ("simulator_seconds", "wall_seconds"):
                if seconds(group[k], k) <= 0: raise ProtocolError("positive finite time cap required")
        if seconds(self.budget["timeout_seconds"]) != 30:
            raise ProtocolError("frozen single-process timeout is 30 seconds")
        if self.budget.get("automatic_retries") != 0: raise ProtocolError("no automatic retries")

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _meta(self):
        return json.loads(self.db.execute("SELECT payload FROM meta WHERE id=1").fetchone()[0])

    def _event(self, kind, payload):
        prior = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        event = {"kind": kind, "payload": payload, "previous_hash": prior[0] if prior else None}
        self.db.execute("INSERT INTO events(payload,hash) VALUES(?,?)", (json.dumps(event), digest(event)))

    def _state(self, state, reason):
        meta = self._meta(); meta["state"] = state; meta["reason"] = reason
        meta["global_lifecycle"] = {"status": "terminated" if state == "halt" else "active",
                                    "ended_wall": self.wall_clock() if state == "halt" else None}
        self.db.execute("UPDATE meta SET payload=? WHERE id=1", (json.dumps(meta),))
        self._event("state", {"state": state, "reason": reason, "global_lifecycle": meta["global_lifecycle"]})
        if state == "halt":
            for cohort, life in meta["cohort_lifecycles"].items():
                if life["status"] == "active": self._cohort(cohort, "terminated", reason)

    def halt(self, reason, state="halt"):
        with self.transaction():
            # An accounting/time halt cannot be softened into a review by a later error.
            if self._meta()["state"] == "halt" and state == "await_review": return
            self._state(state, reason)

    def records(self, kind):
        return [e["payload"] for payload, in self.db.execute("SELECT payload FROM events ORDER BY id")
                if (e := json.loads(payload))["kind"] == kind]

    def _cohort(self, cohort, status, reason=None):
        meta = self._meta(); old = meta["cohort_lifecycles"].get(cohort)
        life = {"status": status, "started_wall": old["started_wall"] if old else self.wall_clock(),
                "ended_wall": self.wall_clock() if status in {"completed", "terminated"} else None,
                "reason": reason}
        meta["cohort_lifecycles"][cohort] = life
        self.db.execute("UPDATE meta SET payload=? WHERE id=1", (json.dumps(meta),))
        self._event("cohort_lifecycle", {"cohort": cohort, "lifecycle": life})

    def complete_cohort(self, cohort, items):
        from circuitpilot.task9_9_calibration_resolution import resolve, ledger_results, key
        resolved = resolve(ledger_results(self), self.links())
        planned = {key(asdict(i)) for i in items if i.cohort == cohort}
        schedules = [s for s in self.records("schedule_bound") if s["cohort"] == cohort]
        expected_hashes = [digest(asdict(i)) for i in items if i.cohort == cohort]
        if not schedules or schedules[0]["item_hashes"] != expected_hashes:
            raise ProtocolError("completion must bind the durable fixed schedule")
        measured = [r for r in resolved["measurements"] if r["item"]["cohort"] == cohort]
        links = [r for r in resolved["links"] if r["item"]["cohort"] == cohort]
        if (not planned or self._meta()["state"] != "active" or self.summary()["unresolved_run_ids"]
                or {key(r["item"]) for r in measured+links} != planned
                or any(r["action"]["session"] != "continue" for r in measured)
                or any(r["reason"] not in {"model_invalid", "valid_hard_fail"} for r in links)):
            raise ProtocolError("stage incomplete or globally stopped; cannot mark completed")
        with self.transaction():
            life = self._meta()["cohort_lifecycles"].get(cohort)
            if life and life["status"] == "completed": return
            self._cohort(cohort, "completed", "fixed_schedule_resolved")
            if all(self._meta()["cohort_lifecycles"].get(c, {}).get("status") == "completed"
                   for c in self.budget["cohorts"]):
                meta = self._meta()
                meta["global_lifecycle"] = {"status": "completed", "ended_wall": self.wall_clock()}
                self.db.execute("UPDATE meta SET payload=? WHERE id=1", (json.dumps(meta),))
                self._event("global_completed", meta["global_lifecycle"])

    def wall_elapsed(self, cohort=None):
        meta = self._meta()
        if cohort is None:
            end = meta["global_lifecycle"]["ended_wall"]
            return (self.wall_clock() if end is None else end) - meta["started_wall"]
        life = meta["cohort_lifecycles"].get(cohort)
        if life is None: return 0.
        end = life["ended_wall"] if life["status"] in {"completed", "terminated"} else self.wall_clock()
        return end - life["started_wall"]

    def check_wall_room(self, cohort, reserve):
        for name, cap in ((None, self.budget["wall_seconds"]),
                          (cohort, self.budget["cohorts"][cohort]["wall_seconds"])):
            elapsed = self.wall_elapsed(name)
            if elapsed < 0 or elapsed + reserve > cap:
                raise ProtocolError("wall reservation cannot fit global/cohort window")

    def rows(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM attempts ORDER BY rowid")]

    def links(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT payload FROM links ORDER BY id")]

    def audit(self):
        previous = None
        for payload, hash_value in self.db.execute("SELECT payload,hash FROM events ORDER BY id"):
            event = json.loads(payload)
            if event["previous_hash"] != previous or digest(event) != hash_value:
                raise ProtocolError("ledger event hash-chain inconsistency")
            previous = hash_value
        meta = self._meta()
        if any(meta.get(k) != v for k, v in {"version": VERSION, "binding": self.binding,
                   "auth_hash": digest(self.auth), "budget": self.budget, "source_kind": self.source_kind}.items()):
            raise ProtocolError("ledger identity/authorization/budget mismatch; no reset")
        replayed, replayed_links, replayed_meta = {}, [], None
        for payload, in self.db.execute("SELECT payload FROM events ORDER BY id"):
            event = json.loads(payload)
            if event["kind"] == "created": replayed_meta = dict(event["payload"])
            if event["kind"] == "state": replayed_meta.update(event["payload"])
            if event["kind"] == "global_completed": replayed_meta["global_lifecycle"] = event["payload"]
            if event["kind"] == "cohort_lifecycle":
                replayed_meta["cohort_lifecycles"][event["payload"]["cohort"]] = event["payload"]["lifecycle"]
            if event["kind"] == "not_run": replayed_links.append(event["payload"])
            if event["kind"] in {"reserved", "prepared", "started", "finished"}:
                row = event["payload"]; replayed[row["run_id"]] = row
        if meta != replayed_meta or self.links() != replayed_links:
            raise ProtocolError("metadata/not_run table disagrees with durable event replay")
        if replayed != {row["run_id"]: row for row in self.rows()}:
            raise ProtocolError("attempt table disagrees with append-only event replay")
        for row in self.rows():
            if row["state"] == "finished":
                count(row["process_calls"]); seconds(row["process_seconds"])
                if row["process_calls"] != int(row["start_confirmed"]):
                    raise ProtocolError("start/charge disagreement")
            elif row["state"] not in {"reserved", "started", "unresolved"}:
                raise ProtocolError("unknown durable attempt state")

    def reserve(self, item: Item, *, retry_of=None, retry_approval=None):
        self.audit()
        with self.transaction():
            meta, rows = self._meta(), self.rows()
            if any(r["state"] != "finished" for r in rows):
                raise ProtocolError("unresolved attempt: cannot release, restart, or assume timeout cost")
            retry = retry_of is not None
            if retry:
                parent = next((r for r in rows if r["run_id"] == retry_of), None)
                if (not parent or parent.get("event") != "host_io" or parent["item"] != asdict(item)
                        or meta["state"] != "await_review" or meta.get("reason") != "host_io"
                        or not retry_approval or retry_approval.get("status") != "approved"
                        or retry_approval.get("binding") != self.binding
                        or retry_approval.get("retry_of") != retry_of
                        or retry_approval.get("classification") != "confirmed_temporary_host_io"
                        or not retry_approval.get("evidence_hash") or not retry_approval.get("approval_record_id")
                        or any(r.get("retry_of") == retry_of for r in rows)):
                    raise ProtocolError("only one specifically approved identical host-I/O retry")
                if self.source_kind == "real_ngspice" and retry_approval["evidence_hash"] != digest(parent["receipt"]):
                    raise ProtocolError("retry approval must bind the archived failure receipt")
                if self.source_kind == "real_ngspice":
                    prior_directory = Path(parent["directory"])
                    if (json.loads((prior_directory/"lifecycle.json").read_text()) != parent["receipt"]
                            or sha256((prior_directory/"circuit.cir").read_bytes()).hexdigest() != parent.get("process_input_hash")):
                        raise ProtocolError("archived retry input/failure evidence changed")
            elif meta["state"] != "active":
                raise ProtocolError("session stopped; no implicit resumption")
            if meta["global_lifecycle"]["status"] == "completed": raise ProtocolError("session completed")
            if item.cohort not in self.budget["cohorts"]:
                raise ProtocolError("unapproved cohort")
            life = meta["cohort_lifecycles"].get(item.cohort)
            if life and life["status"] != "active": raise ProtocolError("cohort already terminal")
            if retry and item.analysis not in self.budget["cohorts"][item.cohort].get("retry_analyses", []):
                raise ProtocolError("retry reserve cannot be transferred between analysis types")
            extra_items, extra_purposes = set(), set()
            for payload, in self.db.execute("SELECT payload FROM events ORDER BY id"):
                event = json.loads(payload)
                if event["kind"] == "holdout_authorized":
                    extra_items.update(event["payload"]["approved_item_hashes"]); extra_purposes.add("ota_holdout")
            if self.source_kind == "real_ngspice" and digest(asdict(item)) not in set(self.auth.get("approved_item_hashes", [])) | extra_items:
                raise ProtocolError("real attempt not in approved fixed schedule")
            if self.source_kind == "real_ngspice" and item.policy.purpose not in set(self.auth.get("approved_purposes", [])) | extra_purposes:
                raise ProtocolError("cohort execution not separately authorized")
            if not retry and any(r["item"] == asdict(item) for r in rows):
                raise ProtocolError("analysis already attempted; require explicit retry, never duplicate main launch")
            timeout = self.budget["timeout_seconds"]
            for name, limits, subset in [("global", self.budget, rows),
                    (item.cohort, self.budget["cohorts"][item.cohort], [r for r in rows if r["item"]["cohort"] == item.cohort])]:
                quota = "retry_processes" if retry else "main_processes"
                if sum((r.get("retry_of") is not None) == retry for r in subset) >= limits[quota]:
                    raise ProtocolError(f"{name} {quota} exhausted")
                for kind, increment in analysis_charge(item.analysis).items():
                    used = sum(analysis_charge(r["item"]["analysis"])[kind] for r in subset)
                    if used + increment > limits[kind]: raise ProtocolError(f"{name} {kind} limit")
                if sum(r["process_seconds"] for r in subset) + timeout > limits["simulator_seconds"]:
                    raise ProtocolError(f"{name} cumulative time reserve limit")
            self.check_wall_room(item.cohort, timeout)
            run_id = uuid4().hex
            directory = self.root / run_id
            directory.mkdir(exist_ok=False)
            row = {"run_id": run_id, "directory": str(directory), "item": asdict(item), "state": "reserved",
                   "retry_of": retry_of, "retry_approval": retry_approval, "reserved_wall": self.wall_clock(),
                   "reserved_seconds": timeout, "allocated_analyses": analysis_charge(item.analysis),
                   "process_calls": None, "process_seconds": None, "start_confirmed": False}
            if retry: self._state("active", "specifically_approved_host_io_retry")
            if not life: self._cohort(item.cohort, "active")
            self.db.execute("INSERT INTO attempts VALUES(?,?)", (run_id, json.dumps(row)))
            self._event("reserved", row)
            return row

    def authorize_holdout(self, record, *, commit=True):
        """Add a narrower stage approval, never rewrite the initial authorization or budget."""
        self.audit()
        if record in self.records("holdout_authorized"): return
        from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
        from circuitpilot.task9_9_calibration_resolution import resolve, ledger_results, fixture_pass
        resolved = resolve(ledger_results(self), self.links())
        fixtures = [r for r in ledger_results(self) if r["item"]["cohort"] == "fixture_calibration"]
        fixture_ok = fixture_pass(fixtures)
        calibration = [r for r in resolved["measurements"] if r["item"]["cohort"] == "ota_calibration"]
        valid = [r for r in calibration if r["measurement"]["event"] in {"valid_pass", "valid_hard_fail"}
                 and r["action"]["session"] == "continue"]
        cells = {(r["item"]["corner_id"], r["item"]["analysis"]) for r in valid}
        complete = any(sum(r["item"]["evaluation_id"] == key for r in valid) == 45 for key in {r["item"]["evaluation_id"] for r in valid})
        links = [l for l in resolved["links"] if l["item"]["cohort"] == "ota_calibration"]
        cells_required = {(c,a) for c in CANONICAL_CORNER_ORDER for a in ("op", "ac", "transient")}
        if (self._meta()["state"] != "active" or not fixture_ok or cells != cells_required or not complete
                or len(calibration)+len(links) != 360 or self.summary()["unresolved_run_ids"]
                or record.get("status") != "approved" or record.get("binding") != self.binding
                or record.get("holdout_execution_authorized") is not True or not record.get("approval_record_id")
                or record.get("seal_intact") is not True or record.get("seal_precedes_calibration_results") is not True
                or not record.get("approved_item_hashes")):
            raise ProtocolError("holdout stage approval/ledger-derived calibration coverage insufficient")
        if commit:
            with self.transaction(): self._event("holdout_authorized", record)

    def assert_launch_ready(self, row):
        """Recheck elapsed wall budget after preparation and slow file-identity checks."""
        self.audit()
        meta = self._meta()
        if meta["state"] != "active": raise ProtocolError("session halted during preparation")
        current = next(r for r in self.rows() if r["run_id"] == row["run_id"])
        if current["state"] != "reserved": raise ProtocolError("not a fresh reservation")
        cohort = row["item"]["cohort"]
        self.check_wall_room(cohort, row["reserved_seconds"])

    def prepared(self, run_id, input_hash):
        with self.transaction():
            row = next(r for r in self.rows() if r["run_id"] == run_id)
            if row["retry_of"]:
                parent = next(r for r in self.rows() if r["run_id"] == row["retry_of"])
                if parent.get("process_input_hash") != input_hash:
                    raise ProtocolError("retry electrical/input bytes changed")
            self._update(run_id, {"process_input_hash": input_hash}, "prepared")

    def apply_model_clearance(self, record):
        """File-bound manual review, not a re-run or modification of old measurement."""
        self.audit()
        row = next((r for r in self.rows() if r["run_id"] == record.get("run_id")), None)
        if (not row or row["state"] != "finished" or row["event"] != "model_invalid"
                or self._meta()["state"] != "halt" or self._meta().get("reason") != "model_invalid"
                or self.auth.get("allow_local_model_rejection") is not True
                or record.get("status") != "approved" or record.get("binding") != self.binding
                or not record.get("approval_record_id")
                or record.get("evidence_hash") != digest(row["receipt"]["measurement"].get("raw_file_hashes", {}))
                or record.get("systemic_assessment") != "candidate_local_only"
                or not self.summary()["budget_verified"]):
            raise ProtocolError("model rejection review cannot bypass identity/cost/reliability gates")
        measurement = row["receipt"]["measurement"]
        hashes = measurement.get("raw_file_hashes", {})
        if not hashes: raise ProtocolError("raw evidence hash manifest required for manual clearance")
        for name, expected in hashes.items():
            if sha256((Path(row["directory"])/name).read_bytes()).hexdigest() != expected:
                raise ProtocolError("model rejection evidence changed")
        gates = dict(measurement.get("local_gates", {})); gates["systemic_clearance_bound"] = True
        gates["costs_verified"] = self.summary()["accounting_verified"]
        gates["budget_available"] = self.summary()["budget_within_limits"]
        action = decide(Policy(**row["item"]["policy"]), "model_invalid", gates)
        if action.session != "continue": raise ProtocolError("candidate-local reliability gates not met")
        cohort = row["item"]["cohort"]
        # Termination receipts remain archived; reopening uses the SAME start timestamp,
        # so all intervening manual waiting is charged, not refunded.
        life = self._meta()["cohort_lifecycles"][cohort]
        if self.wall_clock()-self._meta()["started_wall"]+30 > self.budget["wall_seconds"]:
            raise ProtocolError("review wait exhausted global room")
        if self.wall_clock()-life["started_wall"]+30 > self.budget["cohorts"][cohort]["wall_seconds"]:
            raise ProtocolError("review wait exhausted cohort room")
        self.check_wall_room(cohort, 30)
        with self.transaction():
            self._event("model_clearance_applied", {"run_id": row["run_id"], "record": record, "action": asdict(action)})
            self._state("active", "explicit_candidate_local_review")
            self._cohort(cohort, "active", "explicit_review_same_clock")

    def _update(self, run_id, change, event):
        row = json.loads(self.db.execute("SELECT payload FROM attempts WHERE run_id=?", (run_id,)).fetchone()[0])
        row.update(change)
        self.db.execute("UPDATE attempts SET payload=? WHERE run_id=?", (json.dumps(row), run_id))
        self._event(event, row)
        return row

    def started(self, run_id, pid):
        if type(pid) is not int or pid <= 0: raise ProtocolError("positive integer PID required")
        with self.transaction():
            row = next(r for r in self.rows() if r["run_id"] == run_id)
            if row["state"] != "reserved": raise ProtocolError("duplicate start")
            self._update(run_id, {"state": "started", "pid": pid, "start_confirmed": True}, "started")

    def finish(self, run_id, *, started, elapsed, event, receipt):
        if type(started) is not bool: raise ProtocolError("explicit start confirmation required")
        elapsed = seconds(elapsed)
        if not started and elapsed != 0: raise ProtocolError("confirmed unstarted cost must be zero")
        with self.transaction():
            row = next(r for r in self.rows() if r["run_id"] == run_id)
            if row["state"] == "finished":
                if (row["process_calls"], row["process_seconds"], row["event"], row["receipt"]) != (int(started), elapsed, event, receipt):
                    raise ProtocolError("conflicting duplicate receipt")
                return row
            if row["start_confirmed"] and not started: raise ProtocolError("cannot erase confirmed start")
            result = self._update(run_id, {"state": "finished", "start_confirmed": started,
                 "process_calls": int(started), "process_seconds": elapsed, "event": event, "receipt": receipt}, "finished")
            if elapsed > self.budget["timeout_seconds"]:
                self._state("halt", "single_process_actual_time_over_cap_including_cleanup")
            for limits, subset in [(self.budget, self.rows()), (self.budget["cohorts"][row["item"]["cohort"]],
                                  [r for r in self.rows() if r["item"]["cohort"] == row["item"]["cohort"]])]:
                if sum(r["process_seconds"] or 0 for r in subset) > limits["simulator_seconds"]:
                    self._state("halt", "actual_runtime_over_cap_including_cleanup")
            for name, cap in [(None, self.budget["wall_seconds"]),
                   (row["item"]["cohort"], self.budget["cohorts"][row["item"]["cohort"]]["wall_seconds"])]:
                wall_elapsed = self.wall_elapsed(name)
                if wall_elapsed < 0 or wall_elapsed > cap: self._state("halt", "wall_cap_or_clock_anomaly")
            return result

    def not_run(self, item, *, parent_run_id, reason):
        with self.transaction():
            link = {"item": asdict(item), "status": "not_run", "reason": reason,
                    "parent_run_id": parent_run_id, "process_calls": 0, "process_seconds": 0}
            self.db.execute("INSERT INTO links(payload) VALUES(?)", (json.dumps(link),))
            self._event("not_run", link)

    def summary(self):
        self.audit(); rows = self.rows()
        known = [r for r in rows if r["state"] == "finished"]
        unknown = [r["run_id"] for r in rows if r["state"] != "finished"]
        meta = self._meta()
        within = (sum(r["process_seconds"] for r in known) <= self.budget["simulator_seconds"]
                  and all(r["process_seconds"] <= self.budget["timeout_seconds"] for r in known)
                  and 0 <= self.wall_elapsed() <= self.budget["wall_seconds"])
        for cohort, limits in self.budget["cohorts"].items():
            subset = [r for r in rows if r["item"]["cohort"] == cohort]
            if subset:
                within &= sum(r["process_seconds"] or 0 for r in subset) <= limits["simulator_seconds"] and 0 <= self.wall_elapsed(cohort) <= limits["wall_seconds"]
        return {"session_state": meta["state"], "source_kind": self.source_kind,
                "entered_evaluations": len({r["item"]["evaluation_id"] for r in rows}),
                "attempts": len(rows), "confirmed_process_calls": sum(r["start_confirmed"] for r in rows),
                "possible_unconfirmed_starts": sum(r["state"] != "finished" and not r["start_confirmed"] for r in rows),
                "allocated_analysis_counts": {k: sum(analysis_charge(r["item"]["analysis"])[k] for r in rows) for k in ("op", "ac", "transient")},
                "known_seconds_subtotal": sum(r["process_seconds"] for r in known),
                "total_seconds": None if unknown else sum(r["process_seconds"] for r in known),
                "unresolved_run_ids": unknown, "unresolved_reserved_seconds": sum(r["reserved_seconds"] for r in rows if r["state"] != "finished"),
                "accounting_verified": not unknown, "budget_within_limits": bool(within), "budget_verified": not unknown and bool(within),
                "linked_not_run": len(self.links()), "retry_attempts": sum(r["retry_of"] is not None for r in rows),
                "cohort_lifecycles": meta["cohort_lifecycles"], "global_wall_elapsed": self.wall_elapsed()}

    def assert_source_kind(self, source_kind):
        if source_kind != self.source_kind: raise ProtocolError("accounting source mismatch")

    def verify_records(self, records, parameter_hash, candidate_hash):
        self.audit()
        if candidate_hash != self.binding["engine_candidate_hash"]:
            raise ProtocolError("accounting engine component identity mismatch")
        expected = {r["run_id"]: r for r in self.rows() if r["item"]["parameter_hash"] == parameter_hash}
        if len(records) != len(expected) or {r["run_id"] for r in records} != set(expected):
            raise ProtocolError("attempt omitted or duplicated from evaluator charges")
        for record in records:
            row = expected[record["run_id"]]
            if row["state"] != "finished" or (record["process_calls"], record["process_seconds"]) != (row["process_calls"], row["process_seconds"]):
                raise ProtocolError("unresolved or altered authoritative receipt")


class ConfirmedTemporaryHostIO(OSError):
    confirmed_not_started = True
    temporary_host_io = True


class RealBackend:
    source_kind = "real_ngspice"

    def __init__(self, executable: Path, expected_sha256: str, auth: dict, binding: dict):
        check_authorization(auth, binding, self.source_kind)  # before touching executable / starting anything
        self.executable, self.expected_hash = Path(executable), expected_sha256
        self.auth, self.binding = auth, binding

    def start(self, directory):
        check_authorization(self.auth, self.binding, self.source_kind)
        if sha256(self.executable.read_bytes()).hexdigest() != self.expected_hash:
            raise ProtocolError("executable identity changed")
        # Logs are closed by the parent immediately; child retains inherited file handles.
        try:
            log_handle = (directory / "console.log").open("xb")
        except OSError as error:
            if getattr(error, "winerror", None) in {32, 33} or error.errno in {errno.EAGAIN, errno.EBUSY}:
                # This occurs BEFORE Popen. Specific human approval is still mandatory.
                raise ConfirmedTemporaryHostIO(
                    f"prelaunch log sharing/temporary host-I/O failure: {error!r}; "
                    f"errno={error.errno!r}, winerror={getattr(error, 'winerror', None)!r}") from error
            raise
        with log_handle as log:
            return subprocess.Popen([str(self.executable), "-b", "-o", "ngspice.log", "circuit.cir"],
                                    cwd=directory, stdout=log, stderr=subprocess.STDOUT)


class Session:
    def __init__(self, ledger: Ledger, backend, *, prepare: Callable, parse: Callable,
                 verify_identity: Callable, monotonic=time.perf_counter):
        if backend.source_kind != ledger.source_kind: raise ProtocolError("backend/ledger kind mismatch")
        if backend.source_kind == "real_ngspice" and (backend.auth != ledger.auth or backend.binding != ledger.binding):
            raise ProtocolError("backend and ledger authorizations must match")
        self.ledger, self.backend = ledger, backend
        self.prepare, self.parse, self.verify_identity, self.clock = prepare, parse, verify_identity, monotonic

    def execute(self, item, *, retry_of=None, retry_approval=None):
        check_authorization(self.ledger.auth, self.ledger.binding, self.backend.source_kind)
        try:
            if self.verify_identity() is not True: raise ProtocolError("identity check must explicitly pass")
            row = self.ledger.reserve(item, retry_of=retry_of, retry_approval=retry_approval)
        except Exception:
            self.ledger.halt("prestart_identity_authorization_budget_or_recovery_error")
            raise
        directory, process = Path(row["directory"]), None
        start, started = None, False
        phase = "prepare"
        try:
            self.prepare(item, directory)
            input_path = directory / "circuit.cir"
            input_hash = sha256(input_path.read_bytes()).hexdigest() if input_path.is_file() else digest(asdict(item))
            self.ledger.prepared(row["run_id"], input_hash)
            phase = "identity"
            if self.verify_identity() is not True: raise ProtocolError("identity changed during preparation")
            phase = "budget"
            self.ledger.assert_launch_ready(row)
            phase = "start"
            start = self.clock()
            process = self.backend.start(directory)
            started = True
            phase = "running"
            self.ledger.started(row["run_id"], process.pid)
            remaining = self.ledger.budget["timeout_seconds"] - (self.clock() - start)
            if remaining <= 0: raise subprocess.TimeoutExpired("PID/start interval", 30)
            returncode = process.wait(timeout=remaining)
            if type(returncode) is not int: raise ProtocolError("exit must be confirmed")
        except BaseException as original:
            cleanup = cleanup_started_process(process) if process is not None else {"confirmed_terminated": False}
            # start() raising is not proof that it never launched: backend must explicitly attest.
            not_started = start is None or process is None and getattr(original, "confirmed_not_started", False) is True
            confirmed = cleanup.get("confirmed_terminated") is True or not_started
            elapsed = 0.0 if not_started else self.clock() - start if confirmed and start is not None else None
            event = ("timeout" if isinstance(original, subprocess.TimeoutExpired) else
                     "host_io" if getattr(original, "temporary_host_io", False) else
                     "identity_error" if phase == "identity" else "budget_exhausted" if phase == "budget" else
                     "integrity_error" if phase == "prepare" else "simulation_error")
            record = {"exception": exception_record(original), "cleanup": cleanup, "event": event,
                      "start_confirmed": started, "elapsed_seconds": elapsed,
                      "process_status": "not_started" if not_started else "terminated" if confirmed else "unresolved",
                      "measurement": {"event": event, "measurement_status": "unavailable"},
                      "action": asdict(decide(item.policy, event))}
            secondary_errors = []
            try:
                with (directory / "lifecycle.json").open("x", encoding="utf-8") as handle:
                    json.dump(record, handle, indent=2); handle.flush(); os.fsync(handle.fileno())
            except BaseException as secondary:
                secondary_errors.append(repr(secondary))
                if hasattr(original, "add_note"): original.add_note(f"secondary accounting/evidence failure: {secondary!r}")
            try:
                if confirmed:
                    self.ledger.finish(row["run_id"], started=not not_started, elapsed=elapsed, event=event, receipt=record)
            except BaseException as secondary:
                secondary_errors.append(repr(secondary))
                if hasattr(original, "add_note"): original.add_note(f"secondary ledger failure: {secondary!r}")
            try:
                known_receipt = confirmed and not secondary_errors
                review = known_receipt and event in {"host_io", "simulation_error", "timeout"}
                self.ledger.halt(event if known_receipt else "cost_unknown", "await_review" if review else "halt")
            except BaseException as secondary:
                if hasattr(original, "add_note"): original.add_note(f"secondary halt failure: {secondary!r}")
            raise
        elapsed = self.clock() - start  # includes PID recording and wait, never capped at timeout
        try:
            result = ({"event": "timeout", "actual_interval_overrun": True} if elapsed > 30 else
                      self.parse(item, directory, row["run_id"], returncode))
            if result.get("event") == "model_invalid":
                gates = dict(result.get("local_gates", {}))
                gates["terminated"] = True
                gates["costs_verified"] = all(r["state"] == "finished" for r in self.ledger.rows() if r["run_id"] != row["run_id"])
                gates["budget_available"] = all(
                    sum(r["process_seconds"] or 0 for r in self.ledger.rows() if group == "global" or r["item"]["cohort"] == item.cohort) + elapsed <= limits["simulator_seconds"]
                    for group, limits in [("global", self.ledger.budget), (item.cohort, self.ledger.budget["cohorts"][item.cohort])])
                gates["budget_available"] &= (0 <= self.ledger.wall_elapsed() <= self.ledger.budget["wall_seconds"]
                    and 0 <= self.ledger.wall_elapsed(item.cohort) <= self.ledger.budget["cohorts"][item.cohort]["wall_seconds"])
                approved = set(self.ledger.auth.get("approved_item_hashes", []))
                for opening in self.ledger.records("holdout_authorized"): approved.update(opening["approved_item_hashes"])
                gates["remaining_cases_preregistered"] = self.backend.source_kind == "synthetic_mock" or digest(asdict(item)) in approved
                if self.ledger.auth.get("allow_local_model_rejection") is not True: gates["systemic_clearance_bound"] = False
                result["local_gates"] = gates
            action = decide(item.policy, result["event"], result.get("local_gates"))
        except BaseException as exc:
            result = {"event": "parse_error", "exception": exception_record(exc)}
            action = decide(item.policy, "parse_error")
        if "parsed_stage" in result:
            result["parsed_stage"].update(process_calls=1, process_seconds=elapsed)
        receipt = {"process_status": "success" if returncode == 0 else "exit_error", "returncode": returncode,
                   "measurement": result, "action": asdict(action)}
        # A parser cannot conceal a known nonzero exit.
        if returncode != 0:
            result["event"] = "simulation_error"; action = decide(item.policy, "simulation_error")
            receipt["action"] = asdict(action)
        result["measurement_status"] = ("valid" if result["event"] in {"valid_pass", "valid_hard_fail", "model_invalid"}
                                          else "not_validated_after_process_error" if result["event"] in {"simulation_error", "timeout"}
                                          else "unavailable" if result["event"] == "missing_evidence" else "invalid")
        result["model_validity"] = "invalid" if result["event"] == "model_invalid" else "valid" if result["event"] in {"valid_pass", "valid_hard_fail"} else "unknown"
        result.setdefault("evidence_issues", [])
        self.ledger.finish(row["run_id"], started=True, elapsed=elapsed, event=result["event"], receipt=json_safe(receipt))
        try:
            with (directory / "receipt.json").open("x", encoding="utf-8") as handle:
                json.dump(json_safe(receipt), handle, sort_keys=True, indent=2, allow_nan=False)
                handle.flush(); os.fsync(handle.fileno())
        except BaseException:
            self.ledger.halt("receipt_evidence_persistence_failure")
            raise
        if action.session != "continue": self.ledger.halt(result["event"], action.session)
        final_row = next(r for r in self.ledger.rows() if r["run_id"] == row["run_id"])
        return {"run_id": row["run_id"], "item": asdict(item), "measurement": result, "action": asdict(action),
                "retry_of": retry_of, "retry_approval": retry_approval, "binding": self.ledger.binding,
                "process_input_hash": final_row["process_input_hash"], "cost_verified": True}

    def run(self, items: list[Item], *, resume=False):
        """Fixed suite, no generation/search, no automatic retries or mode changes."""
        identities = {}
        keys = set()
        try:
            for item in items:
                identity = (item.candidate_id, item.parameter_hash, item.cohort, item.policy)
                if identities.setdefault(item.evaluation_id, identity) != identity:
                    raise ProtocolError("evaluation_id must bind one candidate, purpose and mode")
                key = (item.evaluation_id, item.corner_id, item.analysis)
                if key in keys: raise ProtocolError("duplicate scheduled analysis")
                keys.add(key)
        except ProtocolError:
            self.ledger.halt("schedule_identity_error")
            raise
        from circuitpilot.task9_9_calibration_resolution import ledger_results, resolve, key
        for cohort in {i.cohort for i in items}:
            schedule = {"cohort": cohort, "item_hashes": [digest(asdict(i)) for i in items if i.cohort == cohort]}
            existing_schedule = [s for s in self.ledger.records("schedule_bound") if s["cohort"] == cohort]
            if existing_schedule and existing_schedule != [schedule]:
                self.ledger.halt("resumed_schedule_changed")
                raise ProtocolError("resumed schedule differs from persisted plan")
            if not existing_schedule:
                with self.ledger.transaction(): self.ledger._event("schedule_bound", schedule)
        rejected, results, global_parent = {}, [], None
        existing = {}
        if resume:
            if self.ledger._meta()["state"] != "active" or self.ledger.summary()["unresolved_run_ids"]:
                raise ProtocolError("resume requires explicit resolved review/retry; no automatic recovery")
            prior = resolve(ledger_results(self.ledger), self.ledger.links())
            existing = {key(r["item"]): r for r in prior["measurements"]}
            if any(r["action"]["session"] != "continue" for r in existing.values()):
                raise ProtocolError("unrecovered global failure blocks resumed schedule")
            approved_resume = self.ledger.records("model_clearance_applied") or any(
                r.get("retry_of") for r in self.ledger.rows())
            if not approved_resume: raise ProtocolError("no approved resume receipt")
            planned_keys = {key(asdict(i)) for i in items}
            results = [r for r in ledger_results(self.ledger) if key(r["item"]) in planned_keys]
            for r in existing.values():
                if r["action"]["candidate"] == "stop":
                    rejected[r["item"]["evaluation_id"]] = (r["run_id"], r["measurement"]["event"])
        for index, item in enumerate(items):
            if key(asdict(item)) in existing: continue
            if global_parent is not None or item.evaluation_id in rejected:
                parent, reason = (global_parent, "global_stop") if global_parent else rejected[item.evaluation_id]
                self.ledger.not_run(item, parent_run_id=parent, reason=reason)
                if global_parent is None and not any(i.cohort == item.cohort for i in items[index+1:]):
                    self.ledger.complete_cohort(item.cohort, items)
                continue
            try:
                result = self.execute(item)
            except BaseException:
                rows = self.ledger.rows()
                parent = rows[-1]["run_id"] if rows and rows[-1]["item"] == asdict(item) else None
                if parent is None: self.ledger.not_run(item, parent_run_id=None, reason="prestart_global_stop")
                for remaining in items[index + 1:]:
                    self.ledger.not_run(remaining, parent_run_id=parent, reason="global_stop")
                raise
            results.append(result)
            if result["action"]["candidate"] == "stop":
                rejected[item.evaluation_id] = (result["run_id"], result["measurement"]["event"])
            if result["action"]["session"] != "continue" or self.ledger._meta()["state"] != "active":
                global_parent = result["run_id"]
            if global_parent is None and not any(i.cohort == item.cohort for i in items[index+1:]):
                self.ledger.complete_cohort(item.cohort, items)
        if resume:
            for cohort in {i.cohort for i in items}:
                if self.ledger._meta()["state"] == "active": self.ledger.complete_cohort(cohort, items)
        return {"results": results, "accounting": self.ledger.summary(), "skips": self.ledger.links()}
