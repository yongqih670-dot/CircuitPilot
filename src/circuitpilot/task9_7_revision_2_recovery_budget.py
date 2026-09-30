"""Additive, append-only budget boundary for the approved revision-2 recovery."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
from time import monotonic
from typing import Any, Callable

from circuitpilot.simulator import run_ngspice
from circuitpilot.task9_7_revision_2_budget import BudgetExhausted, BudgetLedger, PLAN_SHA256, ROOT

RECOVERY = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2/recovery"
AUTH = RECOVERY / "recovery_authorization.json"
OLD_LEDGER = ROOT / "research_runs/task9_7_phase_b_revision_2/ledger.jsonl"
VERSION = "task9_7_revision_2_controlled_recovery_runner_v1"
LOG_ERROR = re.compile(r"PPerror|\b(?:error(?:\s+on\s+line)?|unknown\s+vector|no\s+such\s+vector)\b\s*:", re.I)


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def required_exports(netlist: str) -> list[tuple[Path, list[str]]]:
    rows = [line.split() for line in netlist.splitlines() if line.startswith("wrdata ")]
    if not rows or any(len(row) < 3 for row in rows):
        raise ValueError("missing or malformed wrdata export")
    paths = [Path(row[1]) for row in rows]
    if len(set(paths)) != len(paths):
        raise ValueError("duplicate wrdata destination")
    return [(Path(row[1]), row[2:]) for row in rows]


def validate_measurement(netlist: str, log: Path, exports: list[tuple[Path, list[str]]]) -> dict[str, Any]:
    if not log.is_file() or not log.stat().st_size:
        raise ValueError("missing or empty ngspice log")
    error_lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
                   if LOG_ERROR.search(line)]
    if error_lines:
        raise ValueError("ngspice log error: " + " | ".join(error_lines[:5]))
    evidence = {}
    for path, expected in exports:
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"missing or empty required output: {path}")
        lines = [row.split() for row in path.read_text(encoding="utf-8", errors="replace").splitlines()
                 if row.strip()]
        if len(lines) < 2 or lines[0][1:] != expected or any(len(row) != len(expected) + 1
                                                            for row in lines[1:]):
            raise ValueError(f"missing/swapped output columns: {path}")
        try:
            values = [float(value) for row in lines[1:] for value in row]
        except ValueError as exc:
            raise ValueError(f"non-numeric output: {path}") from exc
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"nonfinite output: {path}")
        evidence[str(path)] = {"sha256": digest(path), "row_count": len(lines) - 1,
                               "columns": expected}
    return evidence


class RecoveryBudgetLedger(BudgetLedger):
    """Old seven events remain immutable; new WAL sequences continue from eight."""

    def __init__(self, path: Path) -> None:
        authorization = json.loads(AUTH.read_text(encoding="utf-8"))
        old_plan = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2/execution_plan_revision_2.json"
        if (not authorization.get("approved") or digest(old_plan) != PLAN_SHA256 or
                digest(OLD_LEDGER) != authorization["old_ledger_sha256"] or
                authorization["old_plan_sha256"] != PLAN_SHA256 or
                authorization["old_starts"] != 7 or
                authorization["recovery_preflight_starts_max"] != 4 or
                authorization["combined_preflight_starts_max"] != 11 or
                authorization["revised_allocated_processes_max"] != 1013 or
                authorization["global_hard_processes_max"] != 1100 or
                authorization["unallocated_slack_not_spendable"] != 87 or
                authorization["v3_adoption_approved"] or authorization["task10_approved"]):
            raise ValueError("recovery authorization or frozen evidence differs")
        self.authorization = authorization
        self.authorization_sha256 = digest(AUTH)
        self.old_events = [json.loads(line) for line in OLD_LEDGER.read_text(encoding="utf-8").splitlines()
                           if line.strip()]
        self.path = path
        self._lock_file = None
        self.events: list[dict[str, Any]] = []
        self.plan = json.loads(old_plan.read_text(encoding="utf-8"))
        if sum(self.plan["activity_process_allocations"].values()) != 1010:
            raise ValueError("frozen allocations differ")
        self.plan["activity_process_allocations"]["metering_coordinate_parser_preflight"] = 11
        self.plan["allocated_maximum_ngspice_processes"] = 1013
        self.plan["global_limits"]["maximum_wall_seconds_from_first_process"] = 21600

    def _reconcile(self) -> None:
        starts: dict[int, dict[str, Any]] = {}
        finishes: dict[int, dict[str, Any]] = {}
        for event in self.old_events + self.events:
            sequence = event["sequence"]
            if event["type"] == "start":
                if sequence in starts:
                    raise ValueError("duplicate ledger start")
                starts[sequence] = event
            elif event["type"] == "finish":
                if sequence in finishes:
                    raise ValueError("duplicate ledger finish")
                finishes[sequence] = event
            else:
                raise ValueError("unknown ledger event")
        if set(starts) != set(range(1, len(starts) + 1)) or set(finishes) - set(starts):
            raise ValueError("ledger sequence broken")
        if len({item["case_id"] for item in starts.values()}) != len(starts):
            raise ValueError("duplicate case identifier")
        if len([event for event in self.old_events if event["type"] == "start"]) != 7:
            raise ValueError("old preflight start count differs")
        for event in self.events:
            if (event.get("runner_version") != VERSION or event["sequence"] <= 7 or
                    event.get("authorization_sha256") != self.authorization_sha256):
                raise ValueError("new ledger event version/authorization differs")
            if event["type"] == "start":
                if (event["activity"] not in self.plan["activity_process_allocations"] or
                        event["approved_plan_sha256"] != PLAN_SHA256 or
                        not 0 < event["reserved_timeout_seconds"] <= 30):
                    raise ValueError("unallocated or invalid start")
            elif (not math.isfinite(float(event["charged_seconds"])) or
                  float(event["charged_seconds"]) < 0 or
                  event.get("process_status") is None or event.get("measurement_status") is None):
                raise ValueError("invalid process/measurement finish")
        self.starts, self.finishes = starts, finishes
        self.process_count = len(starts)
        self.activity_counts = {key: 0 for key in self.plan["activity_process_allocations"]}
        for event in starts.values():
            self.activity_counts[event["activity"]] += 1
        self.recovery_preflight_count = sum(event["activity"] == "metering_coordinate_parser_preflight"
                                            for event in starts.values() if event["sequence"] > 7)
        if (self.process_count > 1013 or self.process_count > 1100 or
                self.recovery_preflight_count > 4 or
                any(self.activity_counts[key] > maximum for key, maximum in
                    self.plan["activity_process_allocations"].items())):
            raise ValueError("existing ledger exceeds approved process allocation")
        self.simulator_seconds = sum(float(finishes[seq]["charged_seconds"]) if seq in finishes
                                     else float(event["reserved_timeout_seconds"])
                                     for seq, event in starts.items())
        if self.simulator_seconds > 3600:
            raise ValueError("existing ledger exceeds simulator-time allocation")
        self.first_start_utc = (datetime.fromisoformat(starts[8]["timestamp_utc"])
                                if 8 in starts else None)

    def _append(self, payload: dict[str, Any]) -> None:
        if self._lock_file is None:
            raise RuntimeError("recovery ledger lock not held")
        event = {"runner_version": VERSION, "authorization_sha256": self.authorization_sha256,
                 **payload}
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, sort_keys=True, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.events.append(event)
        self._reconcile()

    def run(self, activity: str, case_id: str, netlist_path: Path, *, executable: str,
            log_path: Path, runner: Callable[..., Any] = run_ngspice) -> Any:
        if case_id in {event["case_id"] for event in self.starts.values()}:
            raise RuntimeError("case already launched; no automatic retry")
        if (activity == "metering_coordinate_parser_preflight" and
                self.recovery_preflight_count >= 4):
            raise BudgetExhausted("four additional preflight starts exhausted")
        timeout = self.require_capacity(activity)
        if not netlist_path.is_file():
            raise FileNotFoundError(netlist_path)
        netlist = netlist_path.read_text(encoding="utf-8")
        exports = required_exports(netlist)
        if log_path.exists() or any(path.exists() for path, _ in exports):
            raise RuntimeError("stale log or output exists before charged launch")
        run_root = ROOT / "research_runs/task9_7_phase_b_revision_2_recovery"
        if case_id.startswith("perf_"):
            corner, kind = case_id.removeprefix("perf_").rsplit("_", 1)
            archive = run_root / "performance" / corner / kind
        else:
            archive = run_root / "cases" / activity / case_id
        if any((archive / name).exists() for name in
               {log_path.name, *(path.name for path, _ in exports)}):
            raise RuntimeError("stale archived log or output exists before charged launch")
        sequence = self.process_count + 1
        self._append({"type": "start", "sequence": sequence, "activity": activity,
                      "case_id": case_id, "timestamp_utc": _utc().isoformat(),
                      "netlist_path": str(netlist_path), "netlist_sha256": digest(netlist_path),
                      "log_path": str(log_path), "reserved_timeout_seconds": timeout,
                      "approved_plan_sha256": PLAN_SHA256})
        started = monotonic()
        outcome = None
        process_status = "unknown"
        measurement_status = "not_evaluated"
        evidence: dict[str, Any] = {}
        error: BaseException | None = None
        try:
            outcome = runner(netlist_path, executable=executable, timeout_seconds=timeout,
                             log_path=log_path, preserve_runtime_paths=True)
            process_status = "success" if int(outcome.returncode) == 0 else "nonzero_exit"
            if process_status != "success":
                raise RuntimeError(f"ngspice exit {outcome.returncode}")
            evidence = validate_measurement(netlist, log_path, exports)
            measurement_status = "success"
        except BaseException as exc:
            error = exc
            if process_status == "unknown":
                process_status = f"{type(exc).__name__}: {exc}"
            elif measurement_status == "not_evaluated":
                measurement_status = f"{type(exc).__name__}: {exc}"
        elapsed = max(0.0, monotonic() - started,
                      float(outcome.elapsed_seconds) if outcome is not None else 0.0)
        self._append({"type": "finish", "sequence": sequence, "timestamp_utc": _utc().isoformat(),
                      "charged_seconds": elapsed,
                      "status": "success" if error is None else "failure",
                      "process_status": process_status, "measurement_status": measurement_status,
                      "returncode": int(outcome.returncode) if outcome is not None else None,
                      "measurement_evidence": evidence})
        if error is not None:
            raise error
        return outcome

    def summary(self) -> dict[str, Any]:
        result = super().summary()
        result["runner_version"] = VERSION
        result.update({"old_starts": 7, "new_starts": self.process_count - 7,
                       "recovery_preflight_starts": self.recovery_preflight_count,
                       "old_simulator_seconds": self.authorization["old_simulator_seconds"],
                       "new_wall_first_start_utc": result.pop("first_process_utc"),
                       "unallocated_global_slack_not_spendable": 87,
                       "authorization_sha256": self.authorization_sha256})
        return result
