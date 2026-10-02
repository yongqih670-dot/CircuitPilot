"""Future fixed calibration entry. Default: file-only review, execution fails closed.

This file is an implementation candidate, not authorization. Generation and custody
of sealed holdout are deliberately separate from this execution-only entry.
"""
from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT/"src"))
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, candidate_identity_hash, digest
from circuitpilot.task9_9_calibration_protocol import Policy, ProtocolError
from circuitpilot.task9_9_calibration_session import Item, Ledger, RealBackend, Session, check_authorization, host_identity, VERSION
from circuitpilot.task9_9_calibration_entry import MeasurementAdapter, fixed_schedule, coverage, evaluation_closeout
from circuitpilot.task9_9_calibration_fixtures import fixture_cases
from circuitpilot.task9_9_calibration_resolution import ledger_results, fixture_pass

DEST = SPEC_DIRECTORY/"freeze_candidate_successor"


def read(path): return json.loads(Path(path).read_text(encoding="utf-8"))


def verify_candidate():
    manifest = read(DEST/"freeze_candidate_manifest.json")
    definition = {k:v for k,v in manifest.items() if k != "implementation_candidate_hash"}
    if digest(definition) != manifest["implementation_candidate_hash"]:
        raise ProtocolError("candidate definition hash mismatch")
    if candidate_identity_hash() != manifest["engine_candidate_hash"]:
        raise ProtocolError("pinned measurement engine identity mismatch")
    for row in manifest["implementation_files"]:
        content = (ROOT/row["path"]).read_text(encoding="utf-8").replace("\r\n", "\n").encode()
        if sha256(content).hexdigest() != row["sha256_utf8_lf"]: raise ProtocolError("candidate source changed")
    for row in manifest["artifacts"]:
        if sha256((DEST/row["path"]).read_bytes()).hexdigest() != row["sha256_bytes"]:
            raise ProtocolError("candidate protocol/plan/environment artifact changed")
    environment = read(DEST/"environment_identity.json")
    for row in environment["files"] + [r for package in environment["packages"].values() for r in package["files"]]:
        path = Path(row["path"])
        if not path.is_file() or path.stat().st_size != row["bytes"] or sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ProtocolError("environment/model/executable/package byte identity changed")
    for name, package in environment["packages"].items():
        if importlib.metadata.version(name) != package["version"]: raise ProtocolError("sampler/runtime version changed")
    if environment["python"] != sys.version: raise ProtocolError("Python runtime changed")
    if environment["host_identity"] != host_identity():
        raise ProtocolError("OS/architecture/numerical-runtime environment changed")
    return manifest, environment


def validate_holdout_open(record, *, binding, calibration_report, clearance_costs_verified):
    if (record.get("status") != "approved" or record.get("holdout_execution_authorized") is not True
            or record.get("binding") != binding or not record.get("approval_record_id")
            or record.get("calibration_report_hash") != digest(calibration_report)
            or calibration_report.get("fixture_checks_pass") is not True
            or calibration_report.get("engineering_coverage_status") != "sufficient"
            or calibration_report.get("global_anomalies") != []
            or clearance_costs_verified is not True
            or record.get("seal_precedes_calibration_results") is not True
            or record.get("seal_intact") is not True):
        raise ProtocolError("sealed holdout may not open; calibration/identity/cost/custody gate unmet")


def expected_final_definition(manifest, environment, plan):
    return {"implementation_candidate_hash": manifest["implementation_candidate_hash"],
            "engine_candidate_hash": manifest["engine_candidate_hash"], "physical_definition": manifest["physical_definition"],
            "environment_hash": digest(environment), "plan_semantic_hash": digest(plan),
            "execution_contract_byte_hash": sha256((DEST/"execution_contract.json").read_bytes()).hexdigest()}


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--authorization", type=Path)
    parser.add_argument("--samples", type=Path)
    parser.add_argument("--includes", type=Path)
    parser.add_argument("--purpose", choices=("ota_calibration", "ota_holdout"), default="ota_calibration")
    parser.add_argument("--holdout-open-record", type=Path)
    parser.add_argument("--retry-record", type=Path, help="one explicit, receipt-bound identical host-I/O retry")
    parser.add_argument("--model-clearance-record", type=Path, help="raw-evidence-bound candidate-local review")
    parser.add_argument("--review-record", type=Path, help="archive review only; never resumes a stopped process")
    args = parser.parse_args(argv)
    # No executable/backend/ledger/ sample preparation is touched before this gate.
    if args.execute:
        if not args.authorization: raise ProtocolError("execution requires separate explicit authorization")
        auth = read(args.authorization)
        check_authorization(auth, auth.get("binding", {}), "real_ngspice")
    manifest, environment = verify_candidate()
    if not args.execute:
        print(json.dumps({"implementation_candidate_hash": manifest["implementation_candidate_hash"],
                          "status": "candidate_review_only", "ngspice_starts": 0}))
        return
    binding = auth["binding"]
    plan = read(DEST/"calibration_holdout_plan.json")
    if (binding.get("implementation_candidate_hash") != manifest["implementation_candidate_hash"]
            or binding.get("engine_candidate_hash") != manifest["engine_candidate_hash"]
            or binding.get("environment_hash") != digest(environment)
            or binding.get("plan_semantic_hash") != digest(plan)
            or binding.get("plan_byte_hash") != sha256((DEST/"calibration_holdout_plan.json").read_bytes()).hexdigest()
            or binding.get("runner_version") != VERSION):
        raise ProtocolError("authorized binding differs from reviewed candidate/plan/environment")
    freeze = read(auth["final_freeze_record_path"])
    if (freeze.get("status") != "approved" or freeze.get("implementation_candidate_hash") != manifest["implementation_candidate_hash"]
            or freeze.get("final_benchmark_hash") != binding["final_benchmark_hash"]
            or freeze.get("definition") != expected_final_definition(manifest, environment, plan)
            or digest(freeze["definition"]) != binding["final_benchmark_hash"]):
        raise ProtocolError("final identity is not approved and frozen")
    if not args.samples or not args.includes: raise ProtocolError("approved pre-generated samples and model staging are required")
    ledger = Ledger(Path(binding["ledger_path"]), Path(binding["output_root"]), binding=binding, auth=auth,
                    budget=plan["budget"], source_kind="real_ngspice")
    if args.purpose == "ota_holdout":
        if not args.holdout_open_record: raise ProtocolError("separate sealed holdout opening approval required")
        opening = read(args.holdout_open_record)
        calibration_report = read(opening["calibration_report_path"])
        validate_holdout_open(opening, binding=binding, calibration_report=calibration_report,
                              clearance_costs_verified=ledger.summary()["budget_verified"])
        ledger.authorize_holdout(opening, commit=False)  # authoritative gate BEFORE plaintext access
        if opening.get("plaintext_samples_sha256") != sha256(args.samples.read_bytes()).hexdigest():
            ledger.halt("holdout_plaintext_identity_error")
            raise ProtocolError("opened holdout differs from custodian-approved plaintext commitment")
        ledger.authorize_holdout(opening)  # commit approval only after the payload matches
    samples = read(args.samples)
    if len(samples) != (8 if args.purpose == "ota_calibration" else 4): raise ProtocolError("fixed sample count, no replacement")
    if len({s["parameters_hash"] for s in samples}) != len(samples): raise ProtocolError("duplicate samples")
    session_id = auth["session_id"]
    items = fixed_schedule(samples, session_id=session_id, purpose=args.purpose, final_benchmark_hash=binding["final_benchmark_hash"])
    if args.purpose == "ota_calibration":
        probes = [Item(f"{session_id}:{c['id']}:fixture", c["id"], digest(c), c["corner_id"], "op", "fixture_calibration",
                       Policy("fixture_calibration", "full", c["target_type"], c["expected_event"], True)) for c in fixture_cases()]
        items = probes + items
    approved_hashes = opening.get("approved_item_hashes", []) if args.purpose == "ota_holdout" else auth.get("approved_item_hashes", [])
    if {digest(asdict(i)) for i in items} - set(approved_hashes):
        raise ProtocolError("case/analysis schedule not preapproved")
    if sum(bool(p) for p in (args.retry_record, args.model_clearance_record, args.review_record)) > 1:
        raise ProtocolError("one explicit review operation per invocation")
    if args.review_record:
        record = read(args.review_record)
        row = next((r for r in ledger.rows() if r["run_id"] == record.get("run_id")), None)
        if (not row or record.get("status") != "approved" or record.get("binding") != binding
                or not record.get("approval_record_id") or record.get("evidence_hash") != digest(row.get("receipt", {}))):
            raise ProtocolError("manual review must bind the archived attempt")
        with ledger.transaction(): ledger._event("manual_review_no_resume", record)
        print(json.dumps({"status": "review_recorded_no_resume", "accounting": ledger.summary()}))
        return
    existing = any(r["item"]["policy"]["purpose"] == args.purpose or
                   (args.purpose == "ota_calibration" and r["item"]["cohort"] == "fixture_calibration") for r in ledger.rows())
    if existing and not (args.retry_record or args.model_clearance_record):
        raise ProtocolError("existing cohort requires a specific review/retry record; no automatic rerun")
    adapter = MeasurementAdapter(samples=samples, includes_by_process=read(args.includes), binding=binding)
    backend = RealBackend(Path(environment["executable_path"]), environment["executable_hash"], auth, binding)
    session = Session(ledger, backend, prepare=adapter.prepare, parse=adapter.parse,
                      verify_identity=lambda: bool(verify_candidate()))
    # Fixtures first; any unexpected label globally stops rather than opening OTA measurements.
    failure = None
    try:
        if args.retry_record:
            record = read(args.retry_record)
            parent = next((r for r in ledger.rows() if r["run_id"] == record.get("retry_of")), None)
            if not parent: raise ProtocolError("retry parent missing")
            retry_item = next((i for i in items if asdict(i) == parent["item"]), None)
            if retry_item is None: raise ProtocolError("retry parent not in unchanged approved schedule")
            session.execute(retry_item, retry_of=parent["run_id"], retry_approval=record)
        if args.model_clearance_record: ledger.apply_model_clearance(read(args.model_clearance_record))
        output = session.run(items, resume=existing)
    except BaseException as exc:
        failure = exc
        output = {"results": ledger_results(ledger), "skips": ledger.links(), "accounting": ledger.summary()}
    ota_results = [r for r in output["results"] if r["item"]["policy"]["purpose"] == args.purpose]
    ota_items = [i for i in items if i.policy.purpose == args.purpose]
    ota_links = [r for r in output["skips"] if r["item"]["policy"]["purpose"] == args.purpose]
    report = coverage(ota_results, ota_items, ota_links)
    report["per_evaluation"] = evaluation_closeout(output["results"], items, output["skips"])
    fixture_results = [r for r in output["results"] if r["item"]["policy"]["purpose"] == "fixture_calibration"]
    fixtures_ok = fixture_pass(fixture_results)
    if args.purpose == "ota_holdout": fixtures_ok = calibration_report["fixture_checks_pass"]
    report.update(binding=binding, fixture_checks_pass=fixtures_ok,
        global_anomalies=[] if output["accounting"]["session_state"] == "active" else [output["accounting"]["session_state"]],
        accounting=output["accounting"], purpose=args.purpose)
    path = ledger.path.parent/f"{args.purpose}_coverage_{len(ledger.rows())}_{uuid4().hex}.json"
    with path.open("x", encoding="utf-8") as handle: json.dump(report, handle, sort_keys=True, indent=2)
    print(json.dumps(report, indent=2))
    if failure is not None: raise failure


if __name__ == "__main__": main()
