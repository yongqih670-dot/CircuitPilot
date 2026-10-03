"""Synthetic file-only checks; no independent OTA samples or real execution."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[5]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


REG = load("new_historical_registry", ROOT / "scripts/task9_9_historical_registry.py")
PREP = load("new_file_only_preparation", ROOT / "scripts/task9_9_final_preparation.py")
GEN = load("new_sampling_preparation", ROOT / "scripts/task9_9_partition_preparation.py")


@pytest.fixture(autouse=True)
def forbid_execution(monkeypatch):
    from circuitpilot.task9_9_calibration_session import Ledger, RealBackend
    def forbidden(*args, **kwargs): pytest.fail("real process / real ledger forbidden")
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(Ledger, "__init__", forbidden)
    monkeypatch.setattr(RealBackend, "start", forbidden)


def point():
    return {name: (lo+hi)/2 for name, lo, hi, _ in REG.SEARCH_DIMENSIONS}


@pytest.mark.parametrize("wrapper", [lambda p:p, lambda p:{"parameters":p}, lambda p:[{"parameters":p}],
                                     lambda p:{"parameters":json.dumps(p)}, lambda p:{"designs":[{"id":"old", "parameters":p}]}])
def test_structured_parameter_recovery(wrapper):
    recovery = REG.Recovery(); recovery.walk(wrapper(point()), "Task9.6/history.json")
    assert len(recovery.points) == 1 and len(recovery.records) == 1
    assert recovery.records[0]["independent_validation"] is False


def test_duplicates_retain_sources():
    recovery = REG.Recovery()
    recovery.walk({"parameters":point()}, "Task7/a.json")
    recovery.walk({"parameters":point()}, "Task9.7/b.json")
    assert len(recovery.points) == 1 and len(recovery.records) == 2
    assert {r["source"] for r in recovery.records} == {"Task7/a.json", "Task9.7/b.json"}


@pytest.mark.parametrize("bad", [-1, float("inf"), float("nan"), True])
def test_invalid_values_never_disappear(bad):
    p = point(); p["input_pair_width_m"] = bad
    recovery = REG.Recovery(); recovery.walk(p, "bad.json")
    assert recovery.errors and not recovery.points


def test_bounds_mapping_is_frozen_inverse():
    from circuitpilot.task7_protocol import decode_unit_candidate
    for vector in ([0.]*12, [1.]*12, [.3]*12):
        assert REG.unit(decode_unit_candidate(vector)) == pytest.approx(vector, abs=1e-14)


def test_existing_roundoff_canonical_contract():
    p = point(); p["compensation_capacitance_f"] = 5.000000000000001e-12
    recovery = REG.Recovery(); recovery.walk(p, "old.json")
    assert not recovery.errors
    assert recovery.aliases[REG.digest(p)] == REG.digest(REG.canonical_parameters(p))


def test_csv_embedded_parameters():
    text = io.StringIO(); import csv
    writer = csv.DictWriter(text, fieldnames=["iteration", "parameters"]); writer.writeheader()
    writer.writerow({"iteration":3, "parameters":json.dumps(point())})
    recovery = REG.Recovery(); recovery.parse("old.csv", text.getvalue().encode(), "old.csv")
    assert len(recovery.points) == 1


def test_jsonl_not_parsed_as_single_json():
    payload = (json.dumps({"parameters":point()})+"\n")*2
    recovery = REG.Recovery(); recovery.parse("old.jsonl", payload.encode(), "old.jsonl")
    assert len(recovery.records) == 2 and len(recovery.points) == 1


def test_netlist_recovers_rendered_precision_without_simulation():
    from circuitpilot.task9_9_development_runner import load_experiment_config_frozen
    from circuitpilot.sky130_two_stage_ota import generate_task7_op_netlist
    # Existing archived-development midpoint is used solely as a synthetic renderer fixture.
    text = generate_task7_op_netlist(load_experiment_config_frozen(), point(), invariant_path="a", nfet_corner_path="b",
                                   pfet_corner_path="c", op_output_path="op.dat", device_op_output_path="device.dat")
    recovery = REG.Recovery(); recovery.netlist(text, "Task7/raw/circuit.cir")
    assert not recovery.errors and len(recovery.points) == 1
    assert recovery.records[0]["representation"] == "rendered_12_significant_digit_recovery"


def test_unrecoverable_seven_device_topology_fails_closed():
    text = "\n".join(f"XM{i} a b c d sky130_fd_pr__nfet_01v8 W=2 L=0.5" for i in range(1,8))
    recovery = REG.Recovery(); recovery.netlist(text, "Task7/bad.cir")
    assert recovery.errors and not recovery.points


def test_gzip_recovery():
    import gzip
    recovery = REG.Recovery()
    recovery.parse("old.json.gz", gzip.compress(json.dumps({"parameters":point()}).encode()), "old.json.gz")
    assert len(recovery.points) == 1


def test_new_record_exclusive_creation(tmp_path, monkeypatch):
    monkeypatch.setattr(PREP, "DEST", tmp_path)
    PREP.write_new("one.json", {"status":"synthetic"})
    with pytest.raises(FileExistsError): PREP.write_new("one.json", {"status":"changed"})


def test_new_record_path_cannot_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(PREP, "DEST", tmp_path)
    with pytest.raises(PREP.ProtocolError): PREP.write_new("../escape.json", {})


def test_final_definition_identity_distinct_from_candidate():
    path = PREP.DEST / "final_freeze_record.json"; record = PREP.read(path)
    assert PREP.digest(record["definition"]) == record["final_benchmark_hash"]
    assert record["implementation_candidate_hash"] != record["final_benchmark_hash"]
    assert record["real_simulation_authorized"] is False
    assert record["real_ledger_initialization_authorized"] is False
    assert record["v3_adopted"] is False and record["task10_authorized"] is False


def test_reviewed_tool_binding_matches_freeze():
    from hashlib import sha256
    record = PREP.read(PREP.DEST / "final_freeze_record.json")
    raw = (ROOT / "scripts/task9_9_final_preparation.py").read_text().replace("\r\n", "\n").encode()
    assert sha256(raw).hexdigest() == record["preparation_tool_sha256_utf8_lf"]


def test_frozen_original_proposals_not_retroactively_approved():
    for name in ("final_definition_template.json", "authorization_template.json", "calibration_holdout_plan.json"):
        record = PREP.read(PREP.SUCCESSOR / name)
        assert record["status"] == "proposal_only"


def test_registry_closes_exactly_historical_midpoint_references():
    from circuitpilot.task9_9_development_runner import development_designs
    record = PREP.read(PREP.DEST/"historical_registry_completeness.json")
    recipe = record["additional_historical_recipe"]
    assert recipe["parameters"] == development_designs()["frozen_bounds_midpoint"]
    assert recipe["parameters_hash"] == PREP.digest(recipe["parameters"])
    assert record["resolved_historical_references"] == 98
    assert record["remaining_unresolved_references"] == 0 and record["source_errors"] == 0
    assert recipe["independent_validation"] is False


@pytest.mark.parametrize("name", ["historical_exclusion_registry.json", "historical_registry_coverage.json"])
def test_lossless_registry_archives(name):
    import gzip
    from hashlib import sha256
    record = PREP.read(PREP.DEST/"historical_registry_completeness.json")
    receipt = next(r for r in record["source_archives"] if r["original_path"] == name)
    assert PREP.byte_hash(PREP.DEST/receipt["archive_path"]) == receipt["archive_sha256"]
    h = sha256()
    with gzip.open(PREP.DEST/receipt["archive_path"], "rb") as stream:
        while chunk := stream.read(1024*1024): h.update(chunk)
    assert h.hexdigest() == receipt["original_sha256"] == receipt["decompressed_sha256"]


def test_complete_forbidden_registry_canonical_and_bound():
    import gzip
    from hashlib import sha256
    record = PREP.read(PREP.DEST/"historical_registry_completeness.json")
    path = PREP.DEST/"forbidden_parameters.json.gz"
    assert PREP.byte_hash(path) == record["forbidden_parameters_archive_sha256"]
    raw = gzip.decompress(path.read_bytes())
    assert sha256(raw).hexdigest() == record["forbidden_parameters_payload_sha256"]
    rows = json.loads(raw)
    assert len(rows) == record["distinct_registered_points"]
    assert len({r["parameters_hash"] for r in rows}) == len(rows)
    assert all(PREP.digest(REG.canonical_parameters(r["parameters"])) == r["parameters_hash"] for r in rows)


def test_fixed_real_paths_only_prepared_not_initialized():
    state = PREP.read(PREP.DEST/"pre_execution_state.json")
    assert not Path(state["binding"]["ledger_path"]).exists()
    assert not Path(state["binding"]["output_root"]).exists()
    assert not (PREP.DEST/"fresh_calibration.json").exists()
    assert not (PREP.DEST/"sealed_holdout.json").exists()
    assert state["real_execution_authorization"] == "not_approved"


def test_model_staging_byte_equivalence():
    staging = PREP.read(PREP.DEST/"model_staging_identity.json")
    assert len(staging["files"]) == 25
    for r in staging["files"]:
        assert PREP.byte_hash(r["source"]) == PREP.byte_hash(ROOT/r["staged_path"]) == r["sha256"]


def test_new_execution_proposal_cannot_authorize_real_backend():
    from circuitpilot.task9_9_calibration_session import check_authorization
    proposal = PREP.read(PREP.DEST/"execution_authorization_proposal.json")
    with pytest.raises(PREP.ProtocolError): check_authorization(proposal, proposal["binding"], "real_ngspice")


@pytest.mark.parametrize("partition", ["fresh_calibration", "sealed_holdout"])
def test_pending_custody_request_cannot_generate(partition, tmp_path):
    template = PREP.read(PREP.DEST/(partition+"_generation_request_template.json"))
    with pytest.raises(PREP.ProtocolError):
        GEN.validate_request(template, partition=partition, freeze=PREP.read(PREP.DEST/"final_freeze_record.json"),
            registry=PREP.read(PREP.DEST/"historical_registry_completeness.json"), output=tmp_path/"private.json")


def synthetic_request(partition, output):
    template = PREP.read(PREP.DEST/(partition+"_generation_request_template.json"))
    # IN-MEMORY SYNTHETIC TEST ONLY; never saved as an authorization or passed to the sampler.
    return {**template, "status":"approved", "generation_authorized":True, "isolated_workflow_ready":True,
            "output_path":str(output.resolve()), "calibration_partition_sha256":"a"*64}


def test_holdout_origin_device_blocked_even_with_synthetic_ready_record(tmp_path):
    output = tmp_path/"private.json"; request = synthetic_request("sealed_holdout", output)
    with pytest.raises(PREP.ProtocolError):
        GEN.validate_request(request, partition="sealed_holdout", freeze=PREP.read(PREP.DEST/"final_freeze_record.json"),
            registry=PREP.read(PREP.DEST/"historical_registry_completeness.json"), output=output, calibration_hash="a"*64)


def test_holdout_repository_plaintext_blocked(monkeypatch):
    output = PREP.DEST/"sealed_holdout.json"; request = synthetic_request("sealed_holdout", output)
    request["origin_execution_device_marker"] = "a"*64
    monkeypatch.setenv("COMPUTERNAME", "synthetic_other_device")
    with pytest.raises(PREP.ProtocolError):
        GEN.validate_request(request, partition="sealed_holdout", freeze=PREP.read(PREP.DEST/"final_freeze_record.json"),
            registry=PREP.read(PREP.DEST/"historical_registry_completeness.json"), output=output, calibration_hash="a"*64)


def test_existing_output_not_overwritten(tmp_path):
    output = tmp_path/"synthetic.json"; output.write_text("synthetic fixture")
    request = synthetic_request("fresh_calibration", output)
    with pytest.raises(PREP.ProtocolError):
        GEN.validate_request(request, partition="fresh_calibration", freeze=PREP.read(PREP.DEST/"final_freeze_record.json"),
            registry=PREP.read(PREP.DEST/"historical_registry_completeness.json"), output=output)


def test_prepared_fixed_fixture_hashes_match_pinned_order():
    schedule = PREP.read(PREP.DEST/"pre_execution_schedule.json")
    assert len(schedule["fixture_items"]) == 18
    assert all(r["item_hash"] == PREP.digest(r["item"]) for r in schedule["fixture_items"])
    assert schedule["ota_item_hashes"] is None  # no identities fabricated before samples


def test_file_only_review_does_not_invoke_sampler(monkeypatch, capsys):
    def forbidden(*args, **kwargs): pytest.fail("formal generator called by review")
    monkeypatch.setattr(GEN, "generate_partition", forbidden)
    GEN.main(["--partition", "sealed_holdout"])
    assert json.loads(capsys.readouterr().out)["status"] == "review_only_no_samples"
