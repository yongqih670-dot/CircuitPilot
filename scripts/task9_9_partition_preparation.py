"""Future file-only sampling wrapper. Default review; not called for formal samples here.

Uses ONLY the frozen sampler. Holdout generation requires the named user's isolated
device attestation and refuses the execution device or any repository output path.
It never encrypts, decrypts, starts simulators, creates ledgers or prints parameters.
"""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT/"src"))
from circuitpilot.task9_9_calibration_protocol import ProtocolError
from circuitpilot.task9_9_calibration_sampling import VERSION, generate_partition
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, digest

DEST = SPEC_DIRECTORY/"final_freeze_preparation"


def read(p): return json.loads(Path(p).read_text(encoding="utf-8"))
def bh(p): return sha256(Path(p).read_bytes()).hexdigest()


def validate_request(request, *, partition, freeze, registry, output, calibration_hash=None):
    if (request.get("status") != "approved" or request.get("generation_authorized") is not True
            or request.get("approval_source") != "user_task9_9_final_definition_2026_10_03"
            or request.get("final_benchmark_hash") != freeze["final_benchmark_hash"]
            or request.get("freeze_record_hash") != digest(freeze)
            or request.get("registry_record_hash") != digest(registry)
            or registry.get("complete") is not True
            or request.get("protocol_version") != VERSION
            or request.get("partition") != partition
            or request.get("custodian") != "user"
            or request.get("isolated_workflow_ready") is not True
            or request.get("isolation") != "independent_device"
            or request.get("encryption") != "age_public_key"
            or request.get("private_key_location") != "custodian_independent_device_only"):
        raise ProtocolError("conditional generation requires actual confirmed custody and exact committed freeze/registry")
    if request.get("output_path") != str(output.resolve()):
        raise ProtocolError("generation output must be the single fixed request-bound path")
    if digest(freeze["definition"]) != freeze["final_benchmark_hash"]:
        raise ProtocolError("frozen definition hash differs")
    if partition == "sealed_holdout":
        origin = request.get("origin_execution_device_marker")
        current = sha256(os.environ.get("COMPUTERNAME", "").encode()).hexdigest()
        if (not os.environ.get("COMPUTERNAME") or not origin or origin == current
                or request.get("executing_agent_can_access_device") is not False
                or output.resolve().is_relative_to(ROOT.resolve())
                or not calibration_hash or request.get("calibration_partition_sha256") != calibration_hash):
            raise ProtocolError("holdout must follow calibration on an inaccessible independent device, outside the repository")
    elif partition != "fresh_calibration": raise ProtocolError("unsupported partition")
    if output.exists(): raise ProtocolError("existing generation output; no overwrite/redraw")


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--partition", choices=("fresh_calibration", "sealed_holdout"), required=True)
    parser.add_argument("--request", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--generate", action="store_true")
    args = parser.parse_args(argv)
    if not args.generate:
        print(json.dumps({"status":"review_only_no_samples", "partition":args.partition,
                          "sampler_version":VERSION, "ngspice_starts":0, "ledger_initialized":False})); return
    if not args.request or not args.output: raise ProtocolError("actual approved readiness record and fixed output required")
    request = read(args.request); freeze = read(DEST/"final_freeze_record.json")
    registry = read(DEST/"historical_registry_completeness.json")
    calibration_hash = bh(args.calibration) if args.calibration else None
    validate_request(request, partition=args.partition, freeze=freeze, registry=registry,
                     output=args.output, calibration_hash=calibration_hash)
    # Verify the exact approved code/runtime/model/executable bytes without starting any process.
    spec = importlib.util.spec_from_file_location("frozen_review_entry", ROOT/"scripts/task9_9_calibration.py")
    cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
    cli.verify_candidate()
    forbidden = DEST/"forbidden_parameters.json.gz"
    if bh(forbidden) != registry["forbidden_parameters_archive_sha256"]:
        raise ProtocolError("forbidden archive identity differs")
    payload = gzip.decompress(forbidden.read_bytes())
    if sha256(payload).hexdigest() != registry["forbidden_parameters_payload_sha256"]:
        raise ProtocolError("forbidden payload identity differs")
    parameters = [r["parameters"] for r in json.loads(payload)]
    if args.partition == "sealed_holdout":
        calibration = read(args.calibration)
        if (len(calibration) != 8 or any(s.get("partition") != "fresh_calibration"
                or s.get("final_benchmark_hash") != freeze["final_benchmark_hash"] for s in calibration)):
            raise ProtocolError("actual committed calibration partition required before holdout")
        parameters += [s["parameters"] for s in calibration]
    attempt = args.output.with_name(args.output.name+".generation_attempt.json")
    # Durable no-redraw latch even if generation fails; operator must not use another path/seed.
    attempt.parent.mkdir(parents=True, exist_ok=True)
    with attempt.open("x", encoding="utf-8") as stream:
        json.dump({"status":"started", "partition":args.partition, "request_hash":digest(request),
                   "freeze_record_hash":digest(freeze), "registry_record_hash":digest(registry)}, stream)
    approval = {**request, "forbidden_registry_complete":True}
    try:
        rows = generate_partition(args.partition, approval=approval,
            final_benchmark_hash=freeze["final_benchmark_hash"], forbidden_parameters=parameters)
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(rows, stream, sort_keys=True, indent=2, allow_nan=False); stream.write("\n")
        result = {"status":"generated_not_measured_not_sealed", "partition":args.partition, "count":len(rows),
                  "payload_sha256":bh(args.output), "sample_commitments":[
                      {k:s[k] for k in ("sample_id", "parameters_hash", "final_benchmark_hash")} for s in rows],
                  "generator_source_sha256_utf8_lf":sha256(Path(__file__).read_text().replace("\r\n","\n").encode()).hexdigest(),
                  "calibration_partition_sha256":calibration_hash, "real_ngspice_starts":0, "real_ledger_initialized":False}
    except BaseException as exc:
        result = {"status":"generation_failed_stop_entire_batch_no_redraw", "exception_type":type(exc).__name__,
                  "request_hash":digest(request), "partition":args.partition}
        with args.output.with_name(args.output.name+".failure.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, sort_keys=True, indent=2)
        raise
    with args.output.with_name(args.output.name+".commitments.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, sort_keys=True, indent=2)
    print(json.dumps({k:result[k] for k in ("status", "partition", "count", "payload_sha256", "real_ngspice_starts")}, indent=2))


if __name__ == "__main__": main()
