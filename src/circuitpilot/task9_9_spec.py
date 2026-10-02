"""Versioned, additive candidate-v3 specification. No simulation entry point."""

from __future__ import annotations

from hashlib import sha256
from functools import lru_cache
import json
from math import isfinite, ulp
from pathlib import Path
from typing import Any, Mapping

import yaml

from circuitpilot.sky130_two_stage_ota import DEVICE_ROLES
from circuitpilot.task7_protocol import SEARCH_DIMENSIONS, TASK7_COMPONENT_HASHES
from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER

ROOT = Path(__file__).resolve().parents[2]
SPEC_DIRECTORY = ROOT / "research/sky130/two_stage_ota/task9_9"
IDENTITY_DIRECTORY = SPEC_DIRECTORY / "phase_a_1"
VERSION = "candidate_v3_task9_9_phase_a_v1"
STAGES = ("op", "ac", "transient")


def digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=8)
def load_requirements(directory: Path = SPEC_DIRECTORY) -> dict[str, Any]:
    with (directory / "benchmark_v3_requirements.yaml").open(encoding="utf-8") as stream:
        spec = yaml.safe_load(stream)
    if spec["benchmark_version"] != VERSION:
        raise ValueError("unsupported candidate specification version")
    if set(spec["device_operating_hard_constraints"]["role_rules"]) != set(DEVICE_ROLES):
        raise ValueError("candidate role inventory mismatch")
    if spec["device_operating_hard_constraints"]["universal_vgs_vth_gate"] is not False:
        raise ValueError("universal inversion gate is outside this candidate version")
    return spec


@lru_cache(maxsize=8)
def load_checklist(directory: Path = SPEC_DIRECTORY) -> dict[str, Any]:
    return yaml.safe_load((directory / "benchmark_v3_validity_checklist.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def semantic_hashes() -> dict[str, str]:
    spec = load_requirements()
    controls = json.loads((IDENTITY_DIRECTORY / "control_semantics.json").read_text(encoding="utf-8"))
    return {
        "requirements_hash": digest(spec),
        "validity_rules_hash": digest({"checklist": load_checklist(),
            "validity": spec["evaluation_validity_conditions"],
            "model": spec["model_validity_conditions"],
            "errors": spec["simulation_error_conditions"], "configuration": spec["configuration"],
            "a1_failure_and_accounting_contract": controls["failure_and_accounting"]}),
        "fitness_semantics_hash": digest(spec["fitness_semantics"]),
        "partial_feedback_hash": digest({"physical_feedback_unchanged": spec["partial_feedback_semantics"],
            "a1_mode_binding": controls["mode_binding"]}),
    }


def canonical_parameters(parameters: Mapping[str, float]) -> dict[str, float]:
    if set(parameters) != {row[0] for row in SEARCH_DIMENSIONS}:
        raise ValueError("exactly twelve frozen parameter names are required")
    result = {}
    for name, low, high, _ in SEARCH_DIMENSIONS:
        value = parameters[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            raise ValueError(f"invalid parameter {name}")
        if low <= value <= high:
            result[name] = float(value)
        elif abs(value - low) <= 4 * ulp(low):
            result[name] = low
        elif abs(value - high) <= 4 * ulp(high):
            result[name] = high
        else:
            raise ValueError(f"parameter outside frozen bounds: {name}")
    return result


def expected_identity() -> dict[str, Any]:
    spec = load_requirements()
    return {"benchmark_version": VERSION, "candidate_benchmark_hash": candidate_identity_hash(), **semantic_hashes(),
            "component_hashes": dict(TASK7_COMPONENT_HASHES),
            "executable_hash": spec["configuration"]["executable_hash"],
            "corner_ids": list(CANONICAL_CORNER_ORDER)}


@lru_cache(maxsize=1)
def candidate_identity_hash() -> str:
    manifest = yaml.safe_load((IDENTITY_DIRECTORY / "benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    definition = {key: value for key, value in manifest.items() if key not in {
        "candidate_benchmark_hash", "development_plan_hash", "formal_validation_plan_hash", "budget_arithmetic"}}
    if digest(definition) != manifest.get("candidate_benchmark_hash"):
        raise ValueError("candidate manifest hash differs from its definition")
    if any(manifest.get(name) != value for name, value in semantic_hashes().items()):
        raise ValueError("candidate manifest has stale semantic hashes; rebuild Phase A identity")
    for row in manifest["implementation_files"]:
        actual = sha256((ROOT / row["path"]).read_text(encoding="utf-8").replace("\r\n", "\n").encode()).hexdigest()
        if actual != row["sha256"]:
            raise ValueError("candidate manifest has stale code identity; rebuild Phase A identity")
    return manifest["candidate_benchmark_hash"]


def constraint_ids() -> tuple[str, ...]:
    spec = load_requirements()
    device = spec["device_operating_hard_constraints"]
    return tuple(spec["functional_hard_constraints"]) + tuple(
        f"{role}.{rule}" for role, rules in device["role_rules"].items() for rule in rules)
