"""Build A.1 artifacts separately; never overwrite Phase A records."""

from hashlib import sha256
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, IDENTITY_DIRECTORY, VERSION, digest, semantic_hashes
from task9_9_phase_a import IMPLEMENTATION_FILES, validate_budgets
from circuitpilot.task9_9_replay import replay_development

PARENT_COMMIT = "962e8b6ab8948d2557dc7050e151d39e85541a53"
PARENT_IDENTITY = "63530d171928329753f49a86aca57876e19afdf03d09c106a7fb4f3b2d03b77d"
FILES = IMPLEMENTATION_FILES + [
    "src/circuitpilot/task9_9_accounting.py", "src/circuitpilot/task9_9_development_runner.py",
    "scripts/task9_9_phase_a_1.py", "tests/test_task9_9_phase_a_1.py",
    "scripts/task9_9_phase_a.py",
    "tests/test_task9_9_candidate.py", "tests/test_task9_9_de_and_evidence.py",
    "tests/test_task9_9_identity_replay.py", "tests/task9_9_fixtures.py",
    "research/sky130/two_stage_ota/task9_9/phase_a_1/control_semantics.json",
]


def candidate_definition() -> dict:
    return {"schema_version": "task9_9_implementation_candidate_identity_a1_v2", "benchmark_version": VERSION,
        "implementation_version": "task9_9_phase_a_1_v1", "parent_commit": PARENT_COMMIT,
        "parent_candidate_benchmark_hash": PARENT_IDENTITY,
        "status": "implementation_candidate_not_final_experimental_freeze", **semantic_hashes(),
        "source_hash_policy": "UTF8_LF_normalized_SHA256",
        "implementation_files": [{"path": name, "sha256": sha256((ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n").encode()).hexdigest()} for name in FILES],
        "final_experimental_benchmark_hash": None, "formal_validation_approved": False,
        "development_simulation_approved": False, "task10_gate": "BLOCKED"}


def write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def main() -> None:
    original_files = sorted(path for path in SPEC_DIRECTORY.iterdir() if path.is_file())
    lock = {"parent_commit": PARENT_COMMIT, "parent_candidate_benchmark_hash": PARENT_IDENTITY,
        "files": [{"path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size,
                   "sha256": sha256(path.read_bytes()).hexdigest()} for path in original_files]}
    lock["inventory_sha256"] = digest(lock["files"])
    path = IDENTITY_DIRECTORY / "parent_phase_a_records_lock.json"
    if path.exists():
        if json.loads(path.read_text()) != lock: raise ValueError("original Phase A records changed")
    else: write_json(path, lock)
    parent = yaml.safe_load((SPEC_DIRECTORY / "benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    if parent["candidate_benchmark_hash"] != PARENT_IDENTITY: raise ValueError("parent identity changed")
    definition, plans = candidate_definition(), validate_budgets()
    identity = digest(definition)
    (IDENTITY_DIRECTORY / "benchmark_v3_candidate.yaml").write_text(yaml.safe_dump(
        {**definition, "candidate_benchmark_hash": identity, **plans}, sort_keys=True), encoding="utf-8")
    (IDENTITY_DIRECTORY / "benchmark_v3_candidate.sha256").write_text(identity + "\n", encoding="ascii")
    write_json(IDENTITY_DIRECTORY / "development_replay.json", replay_development())
    # This records the *current* zero-simulation scope; it does not approve the
    # separately proposed future development budget.
    write_json(IDENTITY_DIRECTORY / "phase_a_1_authorization.json", {
        "schema_version": "task9_9_phase_a_1_authorization_v1", "approved_actions": ["necessary_task9_9_repairs", "fake_process_tests", "local_git_commit"],
        "real_ngspice_allowed": False, "maximum_real_processes": 0, "github_push_allowed": False,
        "development_budget_approved": False, "candidate_benchmark_hash": identity, **plans,
        "task10_gate": "BLOCKED"})
    print(json.dumps({"candidate_benchmark_hash": identity, **semantic_hashes(), **plans, "real_ngspice_starts": 0}, indent=2))


if __name__ == "__main__": main()
