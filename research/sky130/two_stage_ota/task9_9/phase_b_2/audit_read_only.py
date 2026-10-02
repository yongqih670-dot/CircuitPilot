"""B2 read-only replay; no runner construction, ledger mutation or process launch."""

import base64
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from xml.etree import ElementTree as ET
import zipfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "src"))
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.task9_9_accounting import AccountingProtocolError, charges
from circuitpilot.task9_9_development_runner import DEVELOPMENT_ORDER, DevelopmentLedger, development_designs, load_development_plan
from circuitpilot.task9_9_evidence import parse_stage_directory
from circuitpilot.task9_9_evaluator import evaluate_candidate, evaluate_stage
from circuitpilot.task9_9_spec import IDENTITY_DIRECTORY, SPEC_DIRECTORY, candidate_identity_hash, digest, expected_identity


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def decode(value):
    if isinstance(value, dict):
        if set(value) == {"__bytes_base64__"}:
            return base64.b64decode(value["__bytes_base64__"])
        return {key: decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decode(item) for item in value]
    return value


@contextmanager
def no_process_starts():
    original_popen, original_system = subprocess.Popen, os.system
    attempts = []

    def forbidden(*args, **kwargs):
        attempts.append("blocked_process_start")
        raise RuntimeError("B2 forbids process starts, including ngspice/version queries")

    subprocess.Popen, os.system = forbidden, forbidden
    try:
        yield attempts
    finally:
        subprocess.Popen, os.system = original_popen, original_system


class ReadOnlyReceiptAuthority:
    """Immutable SQLite receipts authorize replay, not execution or recovery."""

    def __init__(self, path, rows, binding):
        self.path, self.rows, self.binding = str(path.resolve()), rows, binding

    def halt(self, reason):
        raise AccountingProtocolError("read-only replay blocked: " + reason)

    def assert_source_kind(self, kind):
        require(kind == self.binding["backend_kind"] == "real_ngspice", "source mismatch")

    def verify_records(self, records, parameter_hash, candidate_hash):
        expected = {r["run_id"]: r for r in self.rows if r["parameter_hash"] == parameter_hash}
        require(candidate_hash == self.binding["candidate"], "accounting candidate mismatch")
        require(len(records) == len(expected) and {r["run_id"] for r in records} == set(expected), "omitted/duplicated receipt")
        for record in records:
            receipt = expected[record["run_id"]]
            require(receipt["state"] == "finished" and record.get("ledger_id") == self.path, "unresolved/foreign receipt")
            require(charges(record) == charges(receipt) and record["process_status"] == receipt["process_status"]
                    and record["returncode"] == receipt["returncode"], "changed charge/status")


def audit():
    phase = IDENTITY_DIRECTORY
    results, export = read(phase / "development_results.json"), read(phase / "ledger_export.json")
    manifest, authorization = read(phase / "evidence_manifest.json"), read(phase / "development_authorization.json")
    identity, protected = candidate_identity_hash(), {}

    def protect(path, expected_hash=None, expected_size=None):
        raw = path.read_bytes()
        value = sha256(raw).hexdigest()
        require(expected_hash is None or expected_hash == value, "changed bytes: " + str(path))
        require(expected_size is None or expected_size == len(raw), "changed size: " + str(path))
        protected[path] = value
        return raw

    def lock_files(path, base):
        lock = json.loads(protect(path))
        for row in lock["files"]:
            protect(base / row["path"], row["sha256"], row["bytes"])
        return len(lock["files"])

    history_count = lock_files(SPEC_DIRECTORY / "phase_a_history_integrity_lock.json", ROOT)
    parent_count = lock_files(phase / "parent_records_lock.json", ROOT)
    for row in manifest["files"]:
        protect(phase / row["path"], row["sha256"], row["bytes"])
    protect(phase / "evidence_manifest.json")
    require(manifest["file_count"] == len(manifest["files"]) and digest(manifest["files"]) == manifest["inventory_sha256"], "manifest inventory differs")
    import yaml
    definition = yaml.safe_load((phase / "benchmark_v3_candidate.yaml").read_text(encoding="utf-8"))
    for row in definition["implementation_files"]:
        protect(ROOT / row["path"])
    require(identity == results["candidate_benchmark_hash"] == authorization["candidate_benchmark_hash"], "candidate differs")
    require(digest(authorization) == results["authorization_hash"], "authorization differs")
    protect(SPEC_DIRECTORY / "development_simulation_budget.json", results["plan_file_sha256"])
    require(digest(load_development_plan()) == results["plan_hash"], "plan semantics differ")
    for name, key in (("environment.json", "environment_sha256"), ("b0_test_summary.json", "b0_test_summary_sha256")):
        protect(phase / name, authorization[key])
    environment = read(phase / "environment.json")
    protect(Path(environment["executable_path"]), environment["executable_sha256"])
    for process, model in environment["model_fragments"].items():
        for row in model["files"]:
            original = protect(Path(row["path"]), row["sha256"], row["bytes"])
            require(original == protect(phase / "evidence_models" / process / Path(row["path"]).name), "archived model differs")

    b0, suites = read(phase / "b0_test_summary.json"), []
    for key in ("original_194", "additional"):
        row = b0[key]
        suite_list = ET.fromstring(protect(phase / row["path"], row["sha256"])).findall("testsuite")
        require(len(suite_list) == 1, "ambiguous B0 suite")
        suite = suite_list[0]
        props = {p.attrib["name"]: p.attrib["value"] for p in suite.findall("properties/property")}
        actual = {name: int(suite.attrib[name]) for name in ("tests", "failures", "errors", "skipped")}
        require(actual == {name: row[name] for name in actual}, "B0 XML/summary differs")
        require(props["candidate_benchmark_hash"] == identity and props["b0_real_ngspice_starts"] == "0", "B0 identity/process binding differs")
        require(actual["tests"] == len(suite.findall("testcase")) and not any(actual[x] for x in ("failures", "errors", "skipped")), "incomplete B0 cases")
        suites.append({"path": row["path"], **actual})
    require(sum(s["tests"] for s in suites) == b0["total_passed"] == 220, "B0 count differs")

    db = phase / "development_ledger.sqlite3"
    connection = sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        require(connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "SQLite corrupt")
        # SELECT-only audit. Never construct a writable DevelopmentLedger.
        view = object.__new__(DevelopmentLedger)
        view.connection = connection
        view._audit()
        attempts, binding = view._all(), view._meta("binding")
        events = [{"seq": r[0], "body": json.loads(r[1]), "hash": r[2]} for r in connection.execute("SELECT seq,body,hash FROM events ORDER BY seq")]
        require(attempts == results["attempts"] == export["attempts"] and events == export["events"], "ledger/export/result differs")
        require(binding == export["binding"] and view._meta("authorization") == authorization, "ledger binding differs")
        require(view._meta("halt") == results["stop_reason"] == "development stop: model_invalid", "stop differs")
        require(export["totals"] == results["ledger_totals"], "ledger totals differ")
    finally:
        connection.close()
    require(len(attempts) == 10 and len({a["run_id"] for a in attempts}) == 10, "B1 attempts differ")
    require({p.name for p in (phase / "runs").iterdir() if p.is_dir()} == {a["run_id"] for a in attempts}, "unexpected run directory")

    authority = ReadOnlyReceiptAuthority(db, attempts, binding)
    config = load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml").circuit_config
    designs, stages, actual_stages, trace_facts = development_designs(), {}, [], []
    stop_evaluation = None
    for index, attempt in enumerate(attempts):
        require((attempt["design_id"], attempt["corner_id"], attempt["kind"]) == DEVELOPMENT_ORDER[index], "execution order differs")
        directory = Path(attempt["output_directory"])
        raw_manifest = read(directory / "raw_manifest.json")
        require(raw_manifest["run_id"] == attempt["run_id"] and raw_manifest["file_hashes"] == attempt["file_hashes"], "raw manifest differs")
        require(charges(raw_manifest["receipt"]) == charges(attempt), "raw receipt differs")
        for name, value in attempt["file_hashes"].items():
            protect(directory / name, value)
        replayed = parse_stage_directory(directory, kind=attempt["kind"], corner_id=attempt["corner_id"], parameters=designs[attempt["design_id"]],
            base_config=config, run_id=attempt["run_id"], expected_file_hashes=attempt["file_hashes"], process_status=attempt["process_status"],
            returncode=attempt["returncode"], process_seconds=attempt["process_seconds"])
        replayed["ledger_id"] = str(db.resolve())
        require(replayed == decode(read(directory / "parsed_result.json")), "parser replay differs")
        evaluated = evaluate_stage(replayed, corner_id=attempt["corner_id"], kind=attempt["kind"], parameter_hash=attempt["parameter_hash"])
        require(evaluated == decode(read(directory / "stage_evaluation.json")), "stage evaluator replay differs")
        require(evaluated["evaluation_status"] == attempt["measurement_status"], "ledger measurement differs")
        require(attempt["state"] == "finished" and attempt["confirmed_terminated"] and not attempt["fee_uncertain"]
                and attempt["process_status"] == "success" and attempt["returncode"] == 0 and attempt["retry_of"] is None, "unexpected B1 lifecycle")
        stages.setdefault(attempt["design_id"], {}).setdefault(attempt["corner_id"], {})[attempt["kind"]] = replayed
        actual_stages.append({"run_id": attempt["run_id"], "design": attempt["design_id"], "corner": attempt["corner_id"], "analysis": attempt["kind"],
            "process_status": attempt["process_status"], "parser_status": replayed["measurement_status"], "evaluation_status": evaluated["evaluation_status"],
            "seconds": attempt["process_seconds"], "checks": evaluated["checks"], "measured_violations": {k: v for k, v in evaluated["constraints"].items() if v > 0}, "metrics": replayed["metrics"]})
        if attempt["kind"] == "transient":
            trace_facts.append({"run_id": attempt["run_id"], "sample_count": len(replayed["trace"]["time_s"]), "first_s": replayed["trace"]["time_s"][0],
                "last_s": replayed["trace"]["time_s"][-1], "all_recorded_samples_in_range": evaluated["checks"]["transient_model_range_valid"]})
        if index == 9:
            stop_evaluation = evaluated

    per_design = {}
    for design, corner_stages in stages.items():
        bundle = {"identity": expected_identity(), "parameters": designs[design], "mode": "full", "data_tier": "development", "source_kind": "real_ngspice",
            "termination_reason": "development_subset", "additional_attempts": [], "corners": [{"corner_id": c, "stages": s} for c, s in corner_stages.items()]}
        reevaluated = evaluate_candidate(bundle, accounting_authority=authority)
        recorded = results["per_design_benchmark_candidate_evaluation"][design]
        require(all(recorded.get(k) == v for k, v in reevaluated.items()), "candidate reevaluation differs")
        per_design[design] = {key: recorded[key] for key in ("evaluation_status", "coverage_status", "feasibility_status", "development_execution_status",
            "process_calls", "accumulated_ngspice_seconds", "exact_robust_violation")}

    totals = results["ledger_totals"]
    require(totals["actual_process_calls"] == sum(a["process_calls"] for a in attempts) == 10
            and totals["actual_process_seconds"] == sum(a["process_seconds"] for a in attempts), "charge sum differs")
    counts = {key: sum(a["allocated_analyses"][i] for a in attempts) for i, key in enumerate(("op_calls", "ac_calls", "transient_calls"))}
    require(counts == totals["allocated_analysis_calls"] == {"op_calls": 7, "ac_calls": 3, "transient_calls": 3}, "analysis sum differs")
    require(sum(a["evaluation_status"] == "valid" for a in actual_stages) == results["completed_valid_primary_analyses"] == 9, "valid count differs")
    require(results["not_executed_primary_analyses"] == [list(a) for a in DEVELOPMENT_ORDER[10:]], "unexecuted analyses differ")
    require(results["development_execution_status"] == "stopped" and results["development_E2E_ready"] is False and results["formal_validation_ready"] is False, "historical readiness differs")
    require(totals["unresolved_reserved_seconds"] == 0 and totals["budget_verified"] and not totals["has_fee_uncertainty"]
            and not totals["has_start_uncertainty"] and totals["retries"] == 0 and results["budget_deviations"] == [], "budget differs")
    with zipfile.ZipFile(phase / "development_evidence.zip") as archive:
        require(archive.testzip() is None, "ZIP corrupt")
        snapshot = json.loads(archive.read("SNAPSHOT_MANIFEST.json"))
        for row in snapshot["files"]:
            raw = archive.read(row["path"])
            require(len(raw) == row["bytes"] and sha256(raw).hexdigest() == row["sha256"], "ZIP snapshot differs")
    for path, value in protected.items():
        require(sha256(path.read_bytes()).hexdigest() == value, "audit mutated evidence")
    require(candidate_identity_hash() == identity, "identity changed during replay")
    device = stop_evaluation["diagnostics"]["devices"]["second_load"]
    return {"schema_version": "task9_9_b2_read_only_facts_v1", "result": "PASS", "discrepancies_with_B1_record": [], "new_real_ngspice_starts": 0,
        "production_or_historical_writes": 0, "candidate_hash": identity, "authorization_hash": digest(authorization),
        "plan_file_sha256": results["plan_file_sha256"], "plan_semantic_hash": results["plan_hash"], "b0_suites": suites, "b0_total_passed": 220,
        "historical_files_verified": history_count, "parent_records_verified": parent_count, "phase_b_manifest_files_verified": manifest["file_count"],
        "zip_snapshot_files_verified": len(snapshot["files"]), "protected_files_unchanged": len(protected),
        "protected_inventory_hash": digest({str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p): h for p, h in protected.items()}),
        "ledger_sha256": protected[db], "ledger_events_verified": len(events), "read_only_immutable_SQLite": True, "attempts": actual_stages,
        "native_trace_facts": trace_facts, "per_design": per_design, "ledger_totals": totals, "wall_seconds_recorded": results["wall_seconds_from_first_start_intent"],
        "unexecuted": results["not_executed_primary_analyses"], "stop_device": {"role": "second_load", "terminals_v": device["coordinates"]["terminals_v"],
            "signed_v": device["coordinates"]["signed_v"], "oriented_v": device["coordinates"]["device_oriented_v"], "vds_range": device["range"]["axes"]["vds"]},
        "historical_B1_outcome": {"development_execution_status": "stopped", "development_E2E_ready": False, "formal_validation_ready": False},
        "historical_B1_outcome_unchanged": True, "evidence_tier": "development_real_originals_replayed_no_new_measurements"}


if __name__ == "__main__":
    with no_process_starts() as blocked:
        result = audit()
    require(not blocked, "audit attempted a forbidden process")
    result["blocked_process_start_attempts"] = len(blocked)
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
