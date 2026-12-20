"""File-only recovery tests: byte fixtures, never physical simulation results."""

from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from circuitpilot import task9_9_calibration_sampling as sampling
from scipy.stats import qmc


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "task9_9_recovery_preflight_test_module", ROOT / "scripts/task9_9_recovery_preflight.py"
)
recovery = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = recovery
SPEC.loader.exec_module(recovery)


@pytest.fixture(autouse=True)
def forbid_processes(monkeypatch):
    """Guard test operations after numerical-library/platform import initialization."""
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected external process in file-only recovery test")
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "system", forbidden)


@pytest.fixture
def cache(tmp_path):
    phase, target = tmp_path / "phase", tmp_path / "cache"
    fragments = {}
    for corner in ("ff", "tt"):
        names = ["invariant.spice"] + [
            f"sky130_fd_pr__{device}_01v8__{corner}.{kind}.spice"
            for device in ("nfet", "pfet") for kind in ("corner", "pm3")
        ]
        rows = []
        for name in names:
            source = phase / "evidence_models" / corner / name
            source.parent.mkdir(parents=True, exist_ok=True)
            content = f"byte fixture {corner}/{name}\r\n".encode()
            source.write_bytes(content)
            rows.append({"path": str(target / corner / name), "bytes": len(content),
                         "sha256": sha256(content).hexdigest()})
        fragments[corner] = {"files": rows}
    manifest = phase / "environment.json"
    manifest.write_text(json.dumps({"model_fragments": fragments}), encoding="utf-8")
    return SimpleNamespace(phase=phase, target=target, manifest=manifest,
                           digest=sha256(manifest.read_bytes()).hexdigest())


def plan(cache):
    return recovery.load_cache_files(cache.phase, cache.target, cache.digest)


def rewrite_manifest(cache, change):
    payload = json.loads(cache.manifest.read_text())
    change(payload)
    cache.manifest.write_text(json.dumps(payload))
    cache.digest = sha256(cache.manifest.read_bytes()).hexdigest()


def test_default_inspection_does_not_create_cache(cache):
    result = recovery.recover_cache(plan(cache))
    assert result["status"] == "MISSING_CACHE"
    assert result["missing_count"] == 10
    assert not cache.target.exists()


def test_restore_exact_bytes_and_second_run_is_idempotent(cache):
    files = plan(cache)
    result = recovery.recover_cache(files, restore=True)
    assert result["restored_count"] == 10
    before = {f.destination: f.destination.stat().st_mtime_ns for f in files}
    for item in files:
        assert item.source.read_bytes() == item.destination.read_bytes()
    again = recovery.recover_cache(plan(cache), restore=True)
    assert again["status"] == "PASS" and again["restored_count"] == 0
    assert before == {f.destination: f.destination.stat().st_mtime_ns for f in files}


def test_manifest_hash_mismatch_fails_before_writes(cache):
    cache.manifest.write_bytes(cache.manifest.read_bytes() + b" ")
    with pytest.raises(recovery.RecoveryError, match="manifest identity"):
        plan(cache)
    assert not cache.target.exists()


@pytest.mark.parametrize("change", ["source", "destination", "missing_source"])
def test_bad_final_entry_does_not_allow_partial_restoration(cache, change):
    files = plan(cache)
    last = files[-1]
    if change == "source":
        last.source.write_bytes(b"changed")
    elif change == "missing_source":
        last.source.unlink()
    else:
        last.destination.parent.mkdir(parents=True)
        last.destination.write_bytes(b"conflicting user data")
    with pytest.raises((recovery.RecoveryError, FileNotFoundError)):
        recovery.recover_cache(files, restore=True)
    assert not files[0].destination.exists()
    if change == "destination":
        assert last.destination.read_bytes() == b"conflicting user data"


@pytest.mark.parametrize("change", ["escape", "duplicate", "corner", "size"])
def test_invalid_manifest_layout_is_rejected(cache, change):
    def mutate(payload):
        fragments = payload["model_fragments"]
        rows = fragments["ff"]["files"]
        if change == "escape":
            rows[0]["path"] = str(cache.target.parent / "escape" / "invariant.spice")
        elif change == "duplicate":
            rows[-1] = rows[0]
        elif change == "corner":
            fragments["ss"] = fragments.pop("ff")
        else:
            rows[0]["bytes"] = True
    rewrite_manifest(cache, mutate)
    with pytest.raises(recovery.RecoveryError):
        plan(cache)
    assert not cache.target.exists()


@pytest.mark.parametrize("attributes,mode", [(0x400, 0o100644), (0, 0o120777)])
def test_reparse_or_symlink_ancestor_is_rejected(cache, monkeypatch, attributes, mode):
    original = Path.lstat
    def lstat(path, *args, **kwargs):
        if path == cache.target:
            return SimpleNamespace(st_mode=mode, st_file_attributes=attributes)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(recovery.RecoveryError, match="symlink/reparse"):
        plan(cache)


@pytest.mark.parametrize("identical", [True, False])
def test_concurrent_creator_never_gets_overwritten(cache, monkeypatch, identical):
    files = plan(cache)
    first = files[0]
    original = Path.open
    def opened(path, mode="r", *args, **kwargs):
        if path == first.destination and mode == "xb":
            with original(path, "wb") as stream:
                stream.write(first.source.read_bytes() if identical else b"concurrent different bytes")
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", opened)
    if identical:
        result = recovery.recover_cache(files, restore=True)
        assert result["files"][0]["action"] == "concurrent_identical_file"
    else:
        with pytest.raises(recovery.RecoveryError, match="byte identity"):
            recovery.recover_cache(files, restore=True)
        assert first.destination.read_bytes() == b"concurrent different bytes"
        assert not files[1].destination.exists()


def test_cli_missing_cache_is_nonzero_and_report_is_exclusive(cache, tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(recovery, "TASK", cache.phase.parent)
    cache.phase.rename(cache.phase.parent / "phase_b")
    cache.phase = cache.phase.parent / "phase_b"
    monkeypatch.setattr(recovery, "CACHE_ROOT", cache.target)
    monkeypatch.setattr(recovery, "ENVIRONMENT_SHA256", cache.digest)
    monkeypatch.setattr(recovery, "REPORT_ROOT", reports)
    report = reports / "before.json"
    assert recovery.main(["cache", "--report", str(report)]) == 2
    payload = report.read_bytes()
    with pytest.raises(recovery.RecoveryError, match="report already exists"):
        recovery.main(["cache", "--restore", "--report", str(report)])
    assert report.read_bytes() == payload and not cache.target.exists()


def test_cli_failure_preserves_error_evidence(cache, tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setattr(recovery, "REPORT_ROOT", reports)
    def fails(*args, **kwargs):
        raise recovery.RecoveryError("source bytes differ")
    monkeypatch.setattr(recovery, "load_cache_files", fails)
    report = reports / "failure.json"
    assert recovery.main(["cache", "--restore", "--report", str(report)]) == 1
    assert json.loads(report.read_text())["error"] == "source bytes differ"


@pytest.mark.parametrize("name", ["../escape.json", "output.txt"])
def test_report_cannot_escape_or_target_non_json(tmp_path, monkeypatch, name):
    reports = tmp_path / "reports"
    monkeypatch.setattr(recovery, "REPORT_ROOT", reports)
    with pytest.raises(recovery.RecoveryError, match="new JSON"):
        recovery.report_path(reports / name)


@pytest.mark.parametrize("operation", ["process", "system", "partition", "sobol"])
def test_verification_guard_blocks_processes_and_sampling(operation):
    original = sampling.generate_partition, qmc.Sobol
    with recovery.no_processes_or_samples() as attempts:
        call = {"process": subprocess.Popen, "system": os.system,
                "partition": sampling.generate_partition, "sobol": qmc.Sobol}[operation]
        with pytest.raises(recovery.RecoveryError, match="forbids"):
            call("not_executed")
        assert len(attempts) == 1
    assert (sampling.generate_partition, qmc.Sobol) == original


def test_archived_real_model_sources_are_intact_without_touching_cache():
    """Real archive hashes only; this is not a real ngspice integration test."""
    raw = (recovery.TASK / "phase_b/environment.json").read_bytes()
    assert sha256(raw).hexdigest() == recovery.ENVIRONMENT_SHA256
    for corner, model in json.loads(raw)["model_fragments"].items():
        for row in model["files"]:
            source = recovery.TASK / "phase_b/evidence_models" / corner / Path(row["path"]).name
            recovery.checked_bytes(source, row["bytes"], row["sha256"])


def test_actual_final_freeze_not_only_proposal_is_checked():
    path = recovery.TASK / "final_freeze_preparation/final_freeze_record.json"
    record = json.loads(path.read_text())
    verification = {"definition": record["definition"], "final_benchmark_hash": record["final_benchmark_hash"]}
    assert recovery.check_final_freeze(path, verification)["validation_status"] == "pending_independent_validation"
    verification["final_benchmark_hash"] = "0" * 64
    with pytest.raises(recovery.RecoveryError, match="identity or approval"):
        recovery.check_final_freeze(path, verification)


def test_changed_final_freeze_record_is_rejected(tmp_path):
    source = recovery.TASK / "final_freeze_preparation/final_freeze_record.json"
    changed = tmp_path / "changed.json"
    changed.write_bytes(source.read_bytes() + b" ")
    with pytest.raises(recovery.RecoveryError, match="byte identity"):
        recovery.check_final_freeze(changed, {})
