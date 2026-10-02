"""Locked replay, candidate identity, budget arithmetic and history protection."""

import ast
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from circuitpilot.task9_9_replay import replay_development
from circuitpilot.task9_9_spec import ROOT, SPEC_DIRECTORY, IDENTITY_DIRECTORY, digest, load_checklist, semantic_hashes


@pytest.fixture(autouse=True)
def no_processes(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("Phase A process launch forbidden"))


def test_all_new_parser_rejection_ids_are_in_checklist():
    registered = set(load_checklist()["checks"])
    for filename in ("task9_9_evaluator.py", "task9_9_evidence.py", "task9_9_model_validity.py"):
        tree = ast.parse((ROOT / "src/circuitpilot" / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "EvidenceProblem":
                if isinstance(node.args[1], ast.Constant): assert node.args[1].value in registered
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("run_ngspice", "Popen", "system")


def test_numeric_budgets_reconcile():
    sys.path.insert(0, str(ROOT / "scripts"))
    from task9_9_phase_a import validate_budgets
    assert validate_budgets()["budget_arithmetic"] == "pass"


def test_candidate_identity_matches_actual_code_and_semantics():
    sys.path.insert(0, str(ROOT / "scripts"))
    from task9_9_phase_a_1 import candidate_definition
    manifest = yaml.safe_load((IDENTITY_DIRECTORY / "benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    assert manifest["candidate_benchmark_hash"] == digest(candidate_definition())
    for key,value in semantic_hashes().items(): assert manifest[key] == value
    assert manifest["final_experimental_benchmark_hash"] is None
    assert manifest["development_simulation_approved"] is False


def test_tasks6_through9_8_and_legacy_code_match_parent_byte_lock():
    lock = json.loads((SPEC_DIRECTORY / "phase_a_history_integrity_lock.json").read_text())
    assert lock["file_count"] >= 1300
    assert digest(lock["files"]) == lock["inventory_sha256"]
    for row in lock["files"]:
        data = (ROOT / row["path"]).read_bytes()
        assert len(data) == row["bytes"] and sha256(data).hexdigest() == row["sha256"], row["path"]


def test_actual_archive_replay_preserves_v2_and_cannot_create_witness():
    replay = replay_development()
    assert replay["archive_members_verified"] == 4018
    assert replay["unchanged_v2_pass_corners"] == 12
    assert replay["historical_fresh_performance_pass_corners"] == 15
    assert replay["counterfactual_OP_device_contract_pass_corners"] == 15
    assert replay["op_model_range_pass_device_records"] == 105
    assert len(replay["below_threshold_records"]) == 8
    assert replay["candidate_full_evaluation_status"] == "missing_evidence"
    assert replay["candidate_full_feasibility_status"] == "undetermined"
    assert replay["exact_robust_violation"] is None
    assert replay["development_sample"] is True
    assert replay["independent_v3_witness"] is False
    assert replay["new_ngspice_processes"] == 0
