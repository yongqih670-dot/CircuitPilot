"""Build successor identity/B0 evidence and explicit B1 authorization; no SPICE."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.sky130_pvt import task9_corner_model_paths
from circuitpilot.task7_protocol import TASK7_COMPONENT_HASHES, task7_component_hashes
from circuitpilot.task9_9_development_runner import (
    DEVELOPMENT_ORDER, PLAN_SHA256, RUNNER_VERSION, development_designs, load_development_plan,
    validate_real_model_inputs,
)
from circuitpilot.task9_9_spec import (
    SPEC_DIRECTORY, IDENTITY_DIRECTORY, VERSION, candidate_identity_hash, digest, semantic_hashes,
)
from task9_9_phase_a import validate_budgets

PARENT_COMMIT = "97af952a17b397982b944d7c1ccacda4ef3a9303"
PARENT_HASH = "1cab0f37d40fbcdbfa4c4ccb6ce7d3ce433843afe5989378f6ceea54930dbff9"
LEDGER_PATH = "research/sky130/two_stage_ota/task9_9/phase_b/development_ledger.sqlite3"
OUTPUT_ROOT = "research/sky130/two_stage_ota/task9_9/phase_b/runs"


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def candidate_definition() -> dict:
    parent = yaml.safe_load((SPEC_DIRECTORY / "phase_a_1/benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    names = [row["path"] for row in parent["implementation_files"]] + [
        "scripts/task9_9_phase_b.py", "scripts/task9_9_phase_b_execute.py",
        "tests/test_task9_9_phase_b.py", "tests/task9_9_b0_guard.py",
        "research/sky130/two_stage_ota/task9_9/phase_b/control_semantics.json",
    ]
    return {"schema_version": "task9_9_implementation_candidate_identity_phase_b_v3",
        "benchmark_version": VERSION, "implementation_version": "task9_9_phase_b_v2",
        "parent_commit": PARENT_COMMIT, "parent_candidate_benchmark_hash": PARENT_HASH,
        "status": "implementation_candidate_not_final_experimental_freeze", **semantic_hashes(),
        "source_hash_policy": "UTF8_LF_normalized_SHA256",
        "implementation_files": [{"path": name, "sha256": sha256((ROOT/name).read_text(encoding="utf-8").replace("\r\n","\n").encode()).hexdigest()} for name in names],
        "final_experimental_benchmark_hash": None, "formal_validation_approved": False,
        "development_simulation_approved": False,
        "approval_semantics": "candidate does not self-authorize; separate Phase B authorization record",
        "task10_gate": "BLOCKED"}


def verify_parent_records() -> dict:
    names = sorted(path for path in SPEC_DIRECTORY.iterdir() if path.is_file())
    names += sorted(path for path in (SPEC_DIRECTORY/"phase_a_1").rglob("*") if path.is_file())
    lock = {"parent_commit": PARENT_COMMIT, "parent_candidate_benchmark_hash": PARENT_HASH,
        "files": [{"path": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size,
                   "sha256": sha256(path.read_bytes()).hexdigest()} for path in names]}
    lock["inventory_sha256"] = digest(lock["files"])
    destination = IDENTITY_DIRECTORY/"parent_records_lock.json"
    if destination.exists() and json.loads(destination.read_text()) != lock:
        raise RuntimeError("Phase A/A.1 records changed")
    write_json(destination, lock)
    history = json.loads((SPEC_DIRECTORY/"phase_a_history_integrity_lock.json").read_text())
    for row in history["files"]:
        raw = (ROOT/row["path"]).read_bytes()
        if len(raw) != row["bytes"] or sha256(raw).hexdigest() != row["sha256"]:
            raise RuntimeError(f"historical file changed: {row['path']}")
    return {"protected_historical_files_verified": history["file_count"],
        "parent_artifacts_verified": len(lock["files"]), "parent_inventory_sha256": lock["inventory_sha256"]}


def capture_environment() -> dict:
    experiment = load_experiment_config(ROOT/"research/sky130/two_stage_ota/task7_frozen.yaml")
    config = experiment.circuit_config
    components = task7_component_hashes(experiment)
    if components != TASK7_COMPONENT_HASHES: raise RuntimeError("model/component identity differs")
    executable = ROOT/"tools/ngspice/bin/ngspice_con.exe"
    executable_hash = sha256(executable.read_bytes()).hexdigest()
    expected = yaml.safe_load((SPEC_DIRECTORY/"benchmark_v3_requirements.yaml").read_text())["configuration"]["executable_hash"]
    if executable_hash != expected: raise RuntimeError("frozen executable bytes differ")
    fragments = {}
    for process, corner in (("tt","tt__nominal"),("ff","ff__high_v_low_t")):
        # Existing frozen runtime helper copies identical bytes to ASCII cache;
        # this is file preparation, never a simulator/version process.
        paths = task9_corner_model_paths(config.model, process)
        validate_real_model_inputs(config, corner, tuple(path.as_posix() for path in paths))
        extra = [path.with_name(path.name.replace(".corner.spice",".pm3.spice")) for path in paths[1:]]
        fragments[process] = {"include_paths": [path.as_posix() for path in paths],
            "files": [{"path": str(path), "bytes": path.stat().st_size,
                       "sha256": sha256(path.read_bytes()).hexdigest()} for path in [*paths,*extra]]}
    return {"schema_version": "task9_9_phase_b_environment_file_hashes_v1", "python": sys.version,
        "platform": platform.platform(), "executable_path": str(executable), "executable_sha256": executable_hash,
        "component_hashes": components, "model_fragments": fragments,
        "design_parameter_hashes": {name: digest(parameters) for name,parameters in development_designs().items()},
        "plan_file_sha256": PLAN_SHA256, "plan_hash": digest(load_development_plan()),
        "version_probe_processes": 0, "task10_gate": "BLOCKED"}


def build() -> None:
    if (IDENTITY_DIRECTORY/"development_authorization.json").exists():
        raise RuntimeError("authorized candidate is immutable; no rebuild after B1 authorization")
    integrity = verify_parent_records()
    definition, plans = candidate_definition(), validate_budgets()
    identity = digest(definition)
    (IDENTITY_DIRECTORY/"benchmark_v3_candidate.yaml").write_text(yaml.safe_dump(
        {**definition,"candidate_benchmark_hash":identity,**plans},sort_keys=True),encoding="utf-8")
    (IDENTITY_DIRECTORY/"benchmark_v3_candidate.sha256").write_text(identity+"\n",encoding="ascii")
    write_json(IDENTITY_DIRECTORY/"environment.json",capture_environment())
    write_json(IDENTITY_DIRECTORY/"preflight_integrity.json",integrity)
    print(json.dumps({"candidate_benchmark_hash":identity,**plans,**integrity,"b0_ngspice_starts":0},indent=2))


def read_b0_suite(name: str, expected_tests: int | None) -> dict:
    path = IDENTITY_DIRECTORY/name
    suites = ET.parse(path).getroot().findall("testsuite")
    if len(suites) != 1: raise RuntimeError("ambiguous B0 test suite")
    suite = suites[0]
    properties = {row.attrib["name"]:row.attrib["value"] for row in suite.findall("properties/property")}
    if (int(suite.attrib["failures"]) or int(suite.attrib["errors"]) or int(suite.attrib["skipped"])
            or properties.get("candidate_benchmark_hash") != candidate_identity_hash()
            or properties.get("b0_real_ngspice_starts") != "0"
            or (expected_tests is not None and int(suite.attrib["tests"]) != expected_tests)):
        raise RuntimeError("B0 tests failed/unbound/incomplete; cannot authorize B1")
    return {"path":name,"tests":int(suite.attrib["tests"]),"failures":0,"errors":0,"skipped":0,
        "sha256":sha256(path.read_bytes()).hexdigest(),"candidate_benchmark_hash":properties["candidate_benchmark_hash"]}


def authorize() -> None:
    integrity = verify_parent_records()
    original = read_b0_suite("b0_original_194.xml",194)
    added = read_b0_suite("b0_lifecycle_regression.xml",None)
    if added["tests"] < 20: raise RuntimeError("B0 lifecycle test coverage incomplete")
    environment = json.loads((IDENTITY_DIRECTORY/"environment.json").read_text())
    if capture_environment() != environment: raise RuntimeError("environment changed after B0")
    tests = {"candidate_benchmark_hash":candidate_identity_hash(),"original_194":original,"additional":added,
        "total_passed":original["tests"]+added["tests"],"b0_real_ngspice_starts":0,**integrity}
    write_json(IDENTITY_DIRECTORY/"b0_test_summary.json",tests)
    record = {"schema_version":"task9_9_development_authorization_phase_b_v2","approved":True,
        "approval_id":"task9_9_phase_b_user_instruction_2026_10_02",
        "approval_source":"direct_current_user_message",
        "user_approval_reference":"Research Task 9.9 Phase B Controlled Development E2E Validation; B1 only after all B0 tests pass",
        "scope":"development_only","backend_kind":"real_ngspice","b0_passed":True,
        "candidate_benchmark_hash":candidate_identity_hash(),"runner_version":RUNNER_VERSION,
        "plan_file_sha256":PLAN_SHA256,"plan_hash":digest(load_development_plan()),
        "executable_hash":environment["executable_sha256"],"component_hashes":environment["component_hashes"],
        "environment_sha256":sha256((IDENTITY_DIRECTORY/"environment.json").read_bytes()).hexdigest(),
        "b0_test_summary_sha256":sha256((IDENTITY_DIRECTORY/"b0_test_summary.json").read_bytes()).hexdigest(),
        "ledger_path":LEDGER_PATH,"output_root":OUTPUT_ROOT,"primary_process_limit":12,
        "execution_order":[list(row) for row in DEVELOPMENT_ORDER],
        "retry_requires_new_explicit_user_approval":True,"specific_retries_approved":[],
        "automatic_retries":0,"maximum_totals":load_development_plan()["maximum_totals"],
        "cumulative_seconds":420,"wall_seconds":1800,"timeout_seconds":30,
        "reserve_transfer_allowed":False,"formal_validation_approved":False,"v3_adoption_approved":False,
        "task10_gate":"BLOCKED","github_push_approved":False,
        "commit_before_first_start_required":True}
    path = IDENTITY_DIRECTORY/"development_authorization.json"
    if path.exists() and json.loads(path.read_text()) != record:
        raise RuntimeError("existing independent authorization differs")
    write_json(path,record)
    print(json.dumps({"candidate_benchmark_hash":candidate_identity_hash(),"authorization_hash":digest(record),
        "b0_total_passed":tests["total_passed"],"authorization":"B1 only; commit before start",**integrity},indent=2))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("action",choices=("build","authorize"))
    args=parser.parse_args()
    build() if args.action=="build" else authorize()
