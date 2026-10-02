"""Build candidate identity and audit artifacts without running ngspice."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.task9_9_replay import replay_development
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, VERSION, digest, semantic_hashes

PARENT = "01dc75db99d6edc01709a9c934009426cf905efd"
IMPLEMENTATION_FILES = [
    "src/circuitpilot/task9_9_spec.py", "src/circuitpilot/task9_9_model_validity.py",
    "src/circuitpilot/task9_9_evaluator.py", "src/circuitpilot/task9_9_evidence.py",
    "src/circuitpilot/task9_9_fitness.py", "src/circuitpilot/task9_9_replay.py",
    "src/circuitpilot/experiments/optimizers/task9_9_differential_evolution.py",
    "src/circuitpilot/task9_protocol.py", "src/circuitpilot/task7_protocol.py",
    "src/circuitpilot/sky130_two_stage_ota.py", "src/circuitpilot/sky130_pvt.py",
    "src/circuitpilot/parser.py", "src/circuitpilot/experiments/optimizers/base.py",
    "src/circuitpilot/experiments/optimizers/differential_evolution.py",
]


def write_json(name: str, payload: dict) -> None:
    (SPEC_DIRECTORY / name).write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def candidate_definition() -> dict:
    # Normalize text line endings only for new candidate code identities.
    # Historical lock below retains exact bytes, never normalization.
    return {"schema_version": "task9_9_implementation_candidate_identity_v1", "benchmark_version": VERSION,
        "status": "implementation_candidate_not_final_experimental_freeze", "parent_commit": PARENT,
        **semantic_hashes(), "source_hash_policy": "UTF8_LF_normalized_SHA256",
        "implementation_files": [{"path": name, "sha256": sha256((ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n").encode()).hexdigest()} for name in IMPLEMENTATION_FILES],
        "final_experimental_benchmark_hash": None, "formal_validation_approved": False,
        "development_simulation_approved": False, "task10_gate": "BLOCKED"}


def validate_budgets() -> dict:
    dev = json.loads((SPEC_DIRECTORY / "development_simulation_budget.json").read_text())
    formal = json.loads((SPEC_DIRECTORY / "validation_execution_plan.json").read_text())
    for field in ("op_calls", "ac_calls", "transient_calls", "processes"):
        assert dev["maximum_totals"][field] == dev["primary"][field] + dev["retry_reserve"][field]
        assert formal["maximum_totals"][field] == sum(row[field] for row in formal["stages"] + formal["retry_reserves"])
    assert formal["maximum_totals"]["attempted_candidate_evaluations"] == sum(row["candidate_evaluations"] for row in formal["stages"])
    assert formal["maximum_totals"]["unique_cases"] == sum(row["unique_cases"] for row in formal["stages"])
    assert dev["maximum_retries"] == dev["retry_reserve"]["processes"]
    assert formal["maximum_retries"] == sum(row["processes"] for row in formal["retry_reserves"])
    return {"development_plan_hash": digest(dev), "formal_validation_plan_hash": digest(formal), "budget_arithmetic": "pass"}


def historical_lock() -> dict:
    # Only git is invoked, as a read-only inventory operation.
    names = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", PARENT], cwd=ROOT, text=True).splitlines()
    protected = [name for name in names if name.startswith(("research/sky130/", "src/circuitpilot/", "scripts/", "tests/"))]
    files = [{"path": name, "bytes": (ROOT / name).stat().st_size,
              "sha256": sha256((ROOT / name).read_bytes()).hexdigest()} for name in protected]
    return {"schema_version": "task9_9_parent_worktree_byte_lock_v1", "parent_commit": PARENT,
            "file_count": len(files), "inventory_sha256": digest(files), "files": files}


def main() -> None:
    if (SPEC_DIRECTORY / "benchmark_v3_candidate.yaml").exists():
        raise RuntimeError("Phase A records are frozen; use task9_9_phase_a_1.py for additive repair artifacts")
    plans = validate_budgets()
    write_json("phase_a_history_integrity_lock.json", historical_lock())
    replay = replay_development()
    write_json("development_replay.json", replay)
    definition = candidate_definition()
    identity = digest(definition)
    (SPEC_DIRECTORY / "benchmark_v3_candidate.yaml").write_text(yaml.safe_dump(
        {**definition, "candidate_benchmark_hash": identity, **plans}, sort_keys=True), encoding="utf-8")
    (SPEC_DIRECTORY / "benchmark_v3_candidate.sha256").write_text(identity + "\n", encoding="ascii")
    print(json.dumps({"candidate_benchmark_hash": identity, **semantic_hashes(), **plans,
        "new_ngspice_processes": 0, "v2_pass_corners_unchanged": replay["unchanged_v2_pass_corners"],
        "candidate_full_feasibility": replay["candidate_full_feasibility_status"], "task10_gate": "BLOCKED"}, indent=2))


if __name__ == "__main__":
    main()
