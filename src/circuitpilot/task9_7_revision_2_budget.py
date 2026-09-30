"""Independent, durable Task 9.7 revision-2 simulator boundary.

This module does not import or change any historical evaluator or authorization.
"""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from time import monotonic
from typing import Any, Callable

from circuitpilot.simulator import run_ngspice


ROOT = Path(__file__).resolve().parents[2]
REV = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2"
PLAN = REV / "execution_plan_revision_2.json"
AUTH = REV / "phase_b_authorization.json"
PLAN_SHA256 = "16f800e9a910078418ccbf0012a6837e3bb606110b6d13abad7dbf2c12a1ba22"
AUTH_SHA256 = "f5841a88be7922925c3bf4e24e0c4d46c686f8b043e1e1663bde85f317e9be63"
RUNNER_VERSION = "task9_7_phase_b_revision_2_runner_v1"
SAFETY_SECONDS = 5.0


class BudgetExhausted(RuntimeError):
    pass


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class BudgetLedger:
    """One-process-at-a-time append-only WAL; an orphan charges its full timeout."""

    def __init__(self, path: Path, *, plan_path: Path = PLAN,
                 authorization_path: Path = AUTH) -> None:
        if _sha(plan_path) != PLAN_SHA256:
            raise ValueError("approved revision-2 plan SHA-256 differs")
        if _sha(authorization_path) != AUTH_SHA256:
            raise ValueError("independent revision-2 authorization SHA-256 differs")
        self.plan = json.loads(plan_path.read_text(encoding="utf-8"))
        auth = json.loads(authorization_path.read_text(encoding="utf-8"))
        if (auth.get("approved") is not True or auth.get("approved_plan_sha256") != PLAN_SHA256
                or auth.get("formal_v3_adoption_approved") is not False
                or auth.get("task10_approved") is not False
                or self.plan.get("phase_b_approved") is not False
                or self.plan.get("simulation_allowed_now") is not False):
            raise ValueError("separate bounded diagnostic authorization absent")
        if sum(self.plan["activity_process_allocations"].values()) != 1010:
            raise ValueError("allocation changed")
        self.path = path
        self._lock_file = None
        self.events: list[dict[str, Any]] = []

    def __enter__(self) -> "BudgetLedger":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = (self.path.parent / "ledger.lock").open("a+b")
        try:
            self._lock_file.seek(0)
            if self._lock_file.read(1) != b"1":
                self._lock_file.seek(0)
                self._lock_file.write(b"1")
                self._lock_file.flush()
            self._lock_file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self._lock_file.close()
            self._lock_file = None
            raise
        try:
            self.events = []
            if self.path.exists():
                for line in self.path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        self.events.append(json.loads(line))
            self._reconcile()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        if self._lock_file is not None:
            self._lock_file.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            self._lock_file.close()
            self._lock_file = None

    def _reconcile(self) -> None:
        starts: dict[int, dict[str, Any]] = {}
        finishes: dict[int, dict[str, Any]] = {}
        for event in self.events:
            seq = event.get("sequence")
            if event.get("runner_version") != RUNNER_VERSION or not isinstance(seq, int):
                raise ValueError("invalid ledger event version/sequence")
            if event.get("type") == "start":
                if seq in starts or event.get("activity") not in self.plan["activity_process_allocations"]:
                    raise ValueError("duplicate or unallocated start")
                timeout = float(event.get("reserved_timeout_seconds", math.nan))
                if (not math.isfinite(timeout) or timeout <= 0 or
                        timeout > self.plan["global_limits"]["per_process_timeout_seconds"] or
                        event.get("approved_plan_sha256") != PLAN_SHA256 or
                        event.get("authorization_sha256") != AUTH_SHA256):
                    raise ValueError("start lacks valid budget reservation/authorization")
                starts[seq] = event
            elif event.get("type") == "finish":
                if seq in finishes:
                    raise ValueError("duplicate finish")
                charged = float(event.get("charged_seconds", math.nan))
                if not math.isfinite(charged) or charged < 0:
                    raise ValueError("invalid charged simulator time")
                finishes[seq] = event
            else:
                raise ValueError("unknown ledger event")
        if set(starts) != set(range(1, len(starts) + 1)) or set(finishes) - set(starts):
            raise ValueError("ledger start/finish sequence broken")
        cases = [item["case_id"] for item in starts.values()]
        if len(cases) != len(set(cases)):
            raise ValueError("duplicate case launch; resume is unsafe")
        self.starts, self.finishes = starts, finishes
        self.process_count = len(starts)
        self.activity_counts = {key: 0 for key in self.plan["activity_process_allocations"]}
        for item in starts.values():
            self.activity_counts[item["activity"]] += 1
        if any(self.activity_counts[key] > maximum for key, maximum in
               self.plan["activity_process_allocations"].items()):
            raise ValueError("existing ledger exceeds an activity allocation")
        self.simulator_seconds = sum(
            max(0.0, float(finishes[seq]["charged_seconds"])) if seq in finishes
            else float(item["reserved_timeout_seconds"])
            for seq, item in starts.items())
        self.first_start_utc = (datetime.fromisoformat(starts[1]["timestamp_utc"])
                                if starts else None)
        if (self.process_count > self.plan["allocated_maximum_ngspice_processes"]
                or self.simulator_seconds > self.plan["global_limits"]["maximum_accumulated_simulator_seconds"]):
            raise ValueError("existing ledger exceeds approved allocation")

    def _append(self, payload: dict[str, Any]) -> None:
        if self._lock_file is None:
            raise RuntimeError("ledger lock not held")
        event = {"runner_version": RUNNER_VERSION, **payload}
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, sort_keys=True, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.events.append(event)
        self._reconcile()

    def remaining(self, activity: str) -> dict[str, float | int]:
        if activity not in self.plan["activity_process_allocations"]:
            raise ValueError("unapproved activity")
        limits = self.plan["global_limits"]
        wall = 0.0 if self.first_start_utc is None else max(
            0.0, (_utc() - self.first_start_utc).total_seconds())
        return {
            "activity_processes": self.plan["activity_process_allocations"][activity]
            - self.activity_counts[activity],
            "allocated_processes": self.plan["allocated_maximum_ngspice_processes"]
            - self.process_count,
            "global_hard_processes": limits["maximum_ngspice_processes"] - self.process_count,
            "simulator_seconds": limits["maximum_accumulated_simulator_seconds"]
            - self.simulator_seconds,
            "wall_seconds": limits["maximum_wall_seconds_from_first_process"] - wall,
        }

    def require_capacity(self, activity: str) -> float:
        available = self.remaining(activity)
        if min(available["activity_processes"], available["allocated_processes"],
               available["global_hard_processes"]) < 1:
            raise BudgetExhausted(f"process allocation exhausted: {available}")
        timeout = min(float(self.plan["global_limits"]["per_process_timeout_seconds"]),
                      float(available["simulator_seconds"]) - SAFETY_SECONDS,
                      float(available["wall_seconds"]) - SAFETY_SECONDS)
        if timeout < 1.0:
            raise BudgetExhausted(f"simulator/wall time exhausted: {available}")
        return timeout

    def run(self, activity: str, case_id: str, netlist_path: Path, *, executable: str,
            log_path: Path, runner: Callable[..., Any] = run_ngspice) -> Any:
        if case_id in {item["case_id"] for item in self.starts.values()}:
            raise RuntimeError("case already launched; inspect prior evidence before resume")
        timeout = self.require_capacity(activity)
        if not netlist_path.is_file():
            raise FileNotFoundError(netlist_path)
        sequence = self.process_count + 1
        self._append({
            "type": "start", "sequence": sequence, "activity": activity,
            "case_id": case_id, "timestamp_utc": _utc().isoformat(),
            "netlist_path": str(netlist_path), "netlist_sha256": _sha(netlist_path),
            "log_path": str(log_path), "reserved_timeout_seconds": timeout,
            "approved_plan_sha256": PLAN_SHA256, "authorization_sha256": AUTH_SHA256,
        })
        started = monotonic()
        try:
            outcome = runner(netlist_path, executable=executable, timeout_seconds=timeout,
                             log_path=log_path, preserve_runtime_paths=True)
        except BaseException as exc:
            self._append({"type": "finish", "sequence": sequence,
                          "timestamp_utc": _utc().isoformat(),
                          "charged_seconds": max(0.0, monotonic() - started),
                          "status": f"{type(exc).__name__}: {exc}"})
            raise
        elapsed = max(float(outcome.elapsed_seconds), monotonic() - started)
        if not math.isfinite(elapsed):
            raise ValueError("nonfinite process elapsed time")
        self._append({"type": "finish", "sequence": sequence,
                      "timestamp_utc": _utc().isoformat(),
                      "charged_seconds": elapsed, "status": "success",
                      "returncode": int(outcome.returncode)})
        return outcome

    def summary(self) -> dict[str, Any]:
        return {
            "runner_version": RUNNER_VERSION,
            "approved_plan_sha256": PLAN_SHA256,
            "authorization_sha256": AUTH_SHA256,
            "process_count": self.process_count,
            "activity_process_counts": dict(self.activity_counts),
            "accumulated_simulator_seconds": self.simulator_seconds,
            "first_process_utc": self.first_start_utc.isoformat() if self.first_start_utc else None,
            "orphaned_sequences_charged_at_full_timeout": sorted(set(self.starts) - set(self.finishes)),
            "remaining": {key: self.remaining(key) for key in self.activity_counts},
        }
