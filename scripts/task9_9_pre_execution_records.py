"""Additive file-only registry closeout and session/model preparation, never execution."""
from dataclasses import asdict
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, digest, canonical_parameters
from circuitpilot.task9_9_calibration_protocol import Policy, ProtocolError
from circuitpilot.task9_9_calibration_session import Item
from circuitpilot.task9_9_calibration_fixtures import fixture_cases
from circuitpilot.task9_9_development_runner import development_designs, load_experiment_config_frozen, validate_real_model_inputs
from circuitpilot.task9_protocol import CORNER_BY_ID

DEST = SPEC_DIRECTORY / "final_freeze_preparation"
SUCCESSOR = SPEC_DIRECTORY / "freeze_candidate_successor"
VERSION = "task9_9_file_only_execution_preparation_v1"


def read(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def bh(p): return sha256(Path(p).read_bytes()).hexdigest()


def write_new(name, value):
    p = DEST/name
    if not p.resolve().is_relative_to(DEST.resolve()): raise ProtocolError("new preparation artifacts only")
    with p.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, sort_keys=True, indent=2, allow_nan=False); f.write("\n")


def compressed_copy(path):
    target = Path(str(path) + ".gz")
    with path.open("rb") as source, target.open("xb") as out:
        with gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as archive:
            shutil.copyfileobj(source, archive)
    with gzip.open(target, "rb") as stream:
        h = sha256()
        while chunk := stream.read(1024*1024): h.update(chunk)
    if h.hexdigest() != bh(path): raise ProtocolError("compression is not lossless")
    return {"original_path":path.name, "original_bytes":path.stat().st_size, "original_sha256":bh(path),
            "archive_path":target.name, "archive_bytes":target.stat().st_size, "archive_sha256":bh(target),
            "decompressed_sha256":h.hexdigest(), "original_preserved_unchanged":True}


def closeout_registry():
    # Preserve the initial incomplete scan, adding the actual historical recipe rather than guessing parameters.
    registry = read(DEST/"historical_exclusion_registry.json")
    coverage = read(DEST/"historical_registry_coverage.json")
    if coverage["errors"]: raise ProtocolError("unresolved source recovery errors; no completeness assertion")
    recovered = canonical_parameters(development_designs()["frozen_bounds_midpoint"])
    h = digest(recovered)
    unresolved = coverage["unresolved_parameter_references"]
    if {r["hash"] for r in unresolved} != {h}: raise ProtocolError("unresolved references are not exactly the historical midpoint")
    recipe = ROOT/"src/circuitpilot/task9_9_development_runner.py"
    recipe_source_hash = sha256(recipe.read_text().replace("\r\n", "\n").encode()).hexdigest()
    points = {p["parameters_hash"]:p["parameters"] for p in registry["points"]}
    old_count = len(points); points[h] = recovered
    archive_receipts = [compressed_copy(DEST/name) for name in ("historical_exclusion_registry.json", "historical_registry_coverage.json")]
    payload = [{"parameters_hash":k, "parameters":points[k]} for k in sorted(points)]
    data = (json.dumps(payload, sort_keys=True, separators=(",",":"), allow_nan=False)+"\n").encode()
    with (DEST/"forbidden_parameters.json.gz").open("xb") as f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as g: g.write(data)
    summary = {"schema_version":VERSION, "complete":True, "sampling_allowed_by_registry":True,
        "final_benchmark_hash":registry["final_benchmark_hash"], "initial_registry_unchanged":True,
        "initial_scan_complete":False, "source_count":coverage["sources_inspected"], "source_errors":0,
        "resolved_historical_references":len(unresolved), "remaining_unresolved_references":0,
        "canonical_parameter_contract":"unchanged circuitpilot.task9_9_spec.canonical_parameters",
        "source_archives":archive_receipts, "forbidden_parameters_archive_sha256":bh(DEST/"forbidden_parameters.json.gz"),
        "forbidden_parameters_payload_sha256":sha256(data).hexdigest(), "near_exclusion_unit_linf":0.02,
        "distinct_registered_points":len(points), "initial_distinct_points":old_count,
        "structured_points_in_initial_scan":sum("structured_full_precision" in p["representations"] for p in registry["points"]),
        "rendered_only_points_in_initial_scan":sum(p["representations"]==["rendered_12_significant_digit_recovery"] for p in registry["points"]),
        "recovered_source_records":registry["recovered_source_records"]+1,
        "duplicate_source_records":registry["recovered_source_records"]+1-len(points),
        "additional_historical_recipe":{"source":recipe.relative_to(ROOT).as_posix(), "source_sha256_utf8_lf":recipe_source_hash,
            "historical_task":"Task 9.9 B1", "sample_id":"frozen_bounds_midpoint", "function":"development_designs",
            "formula":"(low + high) / 2 in frozen physical bounds, then canonical_parameters",
            "parameters_hash":h, "parameters":recovered, "data_tier":"development", "independent_validation":False},
        "completeness_basis":"initial scan has zero parse/recovery errors; its only unresolved identity equals the byte-pinned B1 development recipe; every unresolved reference resolves exactly to that recovered identity",
        "formal_samples_generated":0, "real_ngspice_starts":0, "real_ledger_initialized":False}
    write_new("historical_registry_completeness.json", summary)
    print(json.dumps({k:summary[k] for k in ("complete", "distinct_registered_points", "resolved_historical_references", "remaining_unresolved_references")}, indent=2))


def prepare():
    freeze = read(DEST/"final_freeze_record.json"); manifest = read(SUCCESSOR/"freeze_candidate_manifest.json")
    environment = read(SUCCESSOR/"environment_identity.json"); plan = read(SUCCESSOR/"calibration_holdout_plan.json")
    registry = read(DEST/"historical_registry_completeness.json")
    if registry["complete"] is not True or digest(freeze["definition"]) != freeze["final_benchmark_hash"]:
        raise ProtocolError("final definition / registry gate not met")
    # File-only checks of source bytes; copy only frozen model include files to a NEW directory.
    config = load_experiment_config_frozen(); primitive = config.model.pdk_root/"libs.ref/sky130_fd_pr/spice"
    staging = DEST/"model_staging"; staging.mkdir(exist_ok=False)
    includes = {}; evidence = []
    for process in ("tt", "ss", "ff", "fs", "sf"):
        directory = staging/process; directory.mkdir()
        sources = [config.model.invariant_path]
        for polarity in ("nfet", "pfet"):
            corner = primitive/f"sky130_fd_pr__{polarity}_01v8__{process}.corner.spice"
            sources += [corner, corner.with_name(corner.name.replace(".corner.spice", ".pm3.spice"))]
        for source in sources:
            target = directory/source.name
            with target.open("xb") as stream: stream.write(source.read_bytes())
            if bh(source) != bh(target): raise ProtocolError("model staging differs")
            evidence.append({"source":str(source), "staged_path":target.relative_to(ROOT).as_posix(),
                             "bytes":target.stat().st_size, "sha256":bh(target)})
        includes[process] = [str(directory/sources[i].name) for i in (0,1,3)]
        corner_id = next(k for k,v in CORNER_BY_ID.items() if v.process_corner == process)
        validate_real_model_inputs(config, corner_id, tuple(includes[process]))
    write_new("model_includes.json", includes)
    write_new("model_staging_identity.json", {"schema_version":VERSION, "files":evidence, "source_electrical_identity_unchanged":True})
    session_id = "task9_9_independent_"+uuid4().hex
    future = DEST/"future_execution"/session_id
    ledger = future/"calibration.sqlite3"; output = future/"runs"
    if ledger.exists() or future.exists(): raise ProtocolError("new fixed session path must not already exist")
    fixtures = [Item(f"{session_id}:{case['id']}:fixture", case["id"], digest(case), case["corner_id"], "op", "fixture_calibration",
                     Policy("fixture_calibration", "full", case["target_type"], case["expected_event"], True)) for case in fixture_cases()]
    binding = {"implementation_candidate_hash":manifest["implementation_candidate_hash"], "engine_candidate_hash":manifest["engine_candidate_hash"],
        "environment_hash":digest(environment), "plan_byte_hash":bh(SUCCESSOR/"calibration_holdout_plan.json"), "plan_semantic_hash":digest(plan),
        "runner_version":"task9_9_calibration_session_v2", "final_benchmark_hash":freeze["final_benchmark_hash"],
        "ledger_path":str(ledger), "output_root":str(output)}
    schedule = {"schema_version":VERSION, "session_id":session_id, "status":"preparation_only",
        "fixture_items":[{"item":asdict(i), "item_hash":digest(asdict(i))} for i in fixtures],
        "ota_item_hashes":None, "ota_item_hashes_status":"pending_actual_committed_partition_identities_not_fabricated",
        "fixed_order":["18 fixtures in frozen fixture_cases order", "8 fresh_calibration in sample_id order", "4 sealed_holdout only after separate opening approval"],
        "corner_order":plan["sampling"]["corner_order"], "analysis_order":plan["sampling"]["analysis_order"],
        "expected_main_items":{"fixture_calibration":18, "ota_calibration":360, "ota_holdout":180},
        "physical_bounds_and_measurements_unchanged":True, "real_ledger_initialized":False}
    write_new("pre_execution_schedule.json", schedule)
    template = read(SUCCESSOR/"authorization_template.json")
    template.update(binding=binding, session_id=session_id, final_freeze_record_path=str(DEST/"final_freeze_record.json"),
        final_definition_approved=True, generation_authorized=False, approved_item_hashes=[], approved_purposes=[],
        status="proposal_only", real_simulation_authorized=False,
        note="new preparation record only; user budget approval and committed samples/seal/item hashes still required")
    write_new("execution_authorization_proposal.json", template)
    write_new("pre_execution_state.json", {"schema_version":VERSION, "session_id":session_id, "binding":binding,
        "freeze_record_sha256":bh(DEST/"final_freeze_record.json"), "registry_record_sha256":bh(DEST/"historical_registry_completeness.json"),
        "final_definition":"approved_pending_independent_validation", "calibration_samples_status":"not_generated",
        "holdout_status":"custodian_method_confirmed_actual_isolated_device_preparation_and_seal_pending",
        "calibration_item_hashes_status":"pending_sample_generation", "holdout_item_hashes_status":"pending_custodian_commitments",
        "real_execution_authorization":"not_approved", "real_ngspice_starts":0, "real_ledger_initialized":False,
        "ledger_file_exists":ledger.exists(), "future_session_directory_exists":future.exists(),
        "wall_start":"first_actual_ledger_creation_global_10800_seconds_including_manual_wait",
        "budget":plan["budget"], "v3_adopted":False, "task10_authorized":False, "github_pushed":False})
    print(json.dumps({"status":"partial_preparation_pending_custodian_and_actual_partitions", "session_id":session_id,
                      "model_files_staged":len(evidence), "real_ngspice_starts":0, "real_ledger_initialized":False}, indent=2))


def custody_records():
    freeze = read(DEST/"final_freeze_record.json"); registry = read(DEST/"historical_registry_completeness.json")
    write_new("custodian_confirmation.json", {"schema_version":VERSION, "status":"method_confirmed_preparation_pending",
        "custodian":"user", "custodian_is_execution_agent":False, "isolation":"independent_device",
        "encryption":"age_public_key", "private_key_location":"custodian_independent_device_only",
        "confirmation_source":"user replies in this chat: 用户本人保管; 独立设备; 采用 age 公钥加密，私钥仅留在独立设备",
        "isolated_workflow_ready":None, "independent_device_tool_identity_checked":False,
        "seal_created":False, "ciphertext_received":False, "holdout_plaintext_seen_by_agent":False,
        "formal_calibration_samples_generated":0, "formal_holdout_samples_generated":0})
    for partition in ("fresh_calibration", "sealed_holdout"):
        write_new(partition+"_generation_request_template.json", {
            "status":"proposal_only", "generation_authorized":False,
            "approval_source":"user_task9_9_final_definition_2026_10_03",
            "final_benchmark_hash":freeze["final_benchmark_hash"], "freeze_record_hash":digest(freeze),
            "registry_record_hash":digest(registry), "protocol_version":"task9_9_independent_sobol_sampling_v1",
            "partition":partition, "custodian":"user", "isolation":"independent_device", "encryption":"age_public_key",
            "private_key_location":"custodian_independent_device_only", "isolated_workflow_ready":False,
            "executing_agent_can_access_device":False,
            "origin_execution_device_marker":sha256(os.environ.get("COMPUTERNAME", "").encode()).hexdigest(),
            "output_path":str(DEST/"fresh_calibration.json") if partition=="fresh_calibration" else None,
            "calibration_partition_sha256":None,
            "note":"new actual request only after custodian readiness; preserve this unapproved template; no keys or plaintext holdout in repository"})
    print(json.dumps({"status":"custodian_method_recorded_actual_device_readiness_and_seal_pending", "formal_samples_generated":0}))


def final_check():
    spec = importlib.util.spec_from_file_location("immutable_preparation_review", ROOT/"scripts/task9_9_final_preparation.py")
    review = importlib.util.module_from_spec(spec); spec.loader.exec_module(review)
    evidence = review.verify()
    inventory = read(DEST/"protected_inventory.json")
    for i, r in enumerate(inventory["files"]):
        p = ROOT/r["path"]
        if not p.is_file() or p.stat().st_size != r["bytes"] or bh(p) != r["sha256"]:
            raise ProtocolError("protected pre-task file changed: "+r["path"])
        if (i+1) % 25000 == 0: print(f"protected byte checks: {i+1}/{len(inventory['files'])}", flush=True)
    state = read(DEST/"pre_execution_state.json")
    if Path(state["binding"]["ledger_path"]).exists() or Path(state["binding"]["output_root"]).exists():
        raise ProtocolError("real execution paths initialized in file-only task")
    if (DEST/"fresh_calibration.json").exists() or (DEST/"sealed_holdout.json").exists():
        raise ProtocolError("unexpected formal partition output")
    from xml.etree import ElementTree as ET
    suite = ET.parse(DEST/"preparation_integration_tests.xml").getroot().find("testsuite")
    if int(suite.get("tests")) != 36 or any(int(suite.get(k,"0")) for k in ("failures","errors","skipped")):
        raise ProtocolError("new preparation test result differs")
    evidence.update(protected_pre_task_files_byte_verified=len(inventory["files"]),
        freeze_commit="b55ef79ba0f4442053a6853e5b351f4d9a04f16d", new_preparation_tests_passed=36,
        new_preparation_test_sha256=bh(DEST/"preparation_integration_tests.xml"),
        formal_calibration_samples_generated=0, formal_holdout_samples_generated=0,
        future_ledger_exists=False, future_output_root_exists=False,
        holdout_plaintext_seen_by_execution_agent=False, holdout_keys_committed=False,
        historical_registry_complete=True, readiness="partial_pending_custodian_device_preparation_and_actual_seal")
    write_new("final_preparation_verification.json", evidence)
    print(json.dumps({"status":"PASS", "protected_files_unchanged":len(inventory["files"]),
                      "new_tests_passed":36, "real_ngspice_starts":0, "real_ledger_initialized":False}, indent=2))


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__); parser.add_argument("command", choices=("closeout-registry", "prepare", "custody-records", "final-check"))
    args = parser.parse_args(); {"closeout-registry":closeout_registry, "prepare":prepare, "custody-records":custody_records, "final-check":final_check}[args.command]()
