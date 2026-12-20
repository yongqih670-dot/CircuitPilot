"""Restore archived cache bytes and verify Task 9.9 without running simulations.

This additive tool never changes frozen sources, approvals, hashes or ledgers.
Cache restoration is opt-in, restricted to ten pinned paths, and never overwrites.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "research/sky130/two_stage_ota/task9_9"
REPORT_ROOT = TASK / "recovery_preflight_20261028"
CACHE_ROOT = Path(
    "C:/Users/Eterna1/AppData/Local/Temp/circuitpilot-task9-pvt-model-cache/"
    "d88fa42b4f42f7b1f698"
)
ENVIRONMENT_SHA256 = "aa649c3111196350772b486146dd02cd3ab40b9b50d34423ab85b212754294db"
FINAL_FREEZE_SHA256 = "e528649732eab6715bb76af8b27c37b7e30b866ddcd2eac546e0ed17e6710d3f"
sys.dont_write_bytecode = True


class RecoveryError(RuntimeError):
    """Recovery cannot proceed without changing or bypassing frozen evidence."""


@dataclass(frozen=True)
class CacheFile:
    """One verified archive and its original, narrowly scoped cache destination."""

    source: Path
    destination: Path
    size: int
    digest: str


def plain_path(path: Path) -> None:
    """Reject symlinks/junctions in every existing path component."""
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise RecoveryError(f"symlink/reparse point is not allowed: {part}")


def checked_bytes(path: Path, size: int, digest: str) -> bytes:
    """Require a plain file whose size and SHA-256 match historical evidence."""
    plain_path(path)
    content = path.read_bytes()
    if len(content) != size or sha256(content).hexdigest() != digest:
        raise RecoveryError(f"byte identity mismatch: {path}")
    return content


def load_cache_files(
    phase: Path, cache_root: Path, expected_environment_hash: str
) -> tuple[CacheFile, ...]:
    """Validate the entire ten-file manifest and all archives before any writes."""
    environment_path = phase / "environment.json"
    plain_path(environment_path)
    raw = environment_path.read_bytes()
    if sha256(raw).hexdigest() != expected_environment_hash:
        raise RecoveryError("historical environment manifest identity changed")
    environment = json.loads(raw)
    fragments = environment["model_fragments"]
    if set(fragments) != {"tt", "ff"}:
        raise RecoveryError("expected exactly the historical TT and FF fragments")
    plain_path(cache_root)
    files: list[CacheFile] = []
    for corner, model in sorted(fragments.items()):
        expected_names = {"invariant.spice"} | {
            f"sky130_fd_pr__{device}_01v8__{corner}.{kind}.spice"
            for device in ("nfet", "pfet") for kind in ("corner", "pm3")
        }
        rows = model["files"]
        names = [Path(row["path"]).name for row in rows]
        if len(rows) != 5 or set(names) != expected_names:
            raise RecoveryError("missing/duplicate/unexpected historical model file")
        for row, name in zip(rows, names):
            destination = cache_root / corner / name
            # Do not use manifest paths as unrestricted write destinations.
            if Path(row["path"]).absolute() != destination.absolute():
                raise RecoveryError(f"destination outside the exact cache allowlist: {row['path']}")
            if not destination.resolve().is_relative_to(cache_root.resolve()):
                raise RecoveryError("cache destination escapes the fixed root")
            plain_path(destination)
            source = phase / "evidence_models" / corner / name
            size, digest = row["bytes"], row["sha256"]
            if type(size) is not int or size <= 0 or not isinstance(digest, str) or len(digest) != 64:
                raise RecoveryError("invalid historical file identity")
            checked_bytes(source, size, digest)
            if destination.exists():
                checked_bytes(destination, size, digest)
            files.append(CacheFile(source, destination, size, digest))
    return tuple(files)


def recover_cache(files: tuple[CacheFile, ...], *, restore: bool = False) -> dict[str, Any]:
    """Inspect, or exclusively create missing files; an interrupted copy is never hidden."""
    # Revalidate the whole plan immediately before restoration. No partial writes
    # on an already detectable corrupt source or conflicting destination.
    contents = [checked_bytes(item.source, item.size, item.digest) for item in files]
    for item in files:
        plain_path(item.destination)
        if item.destination.exists():
            checked_bytes(item.destination, item.size, item.digest)
    rows = []
    for item, content in zip(files, contents):
        existed = item.destination.exists()
        action = "already_matches" if existed else "missing"
        if restore and not existed:
            plain_path(item.destination)
            item.destination.parent.mkdir(parents=True, exist_ok=True)
            plain_path(item.destination)
            try:
                with item.destination.open("xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
            except FileExistsError:
                # A concurrent creator is acceptable only if its bytes match.
                checked_bytes(item.destination, item.size, item.digest)
                action = "concurrent_identical_file"
            else:
                action = "restored"
            checked_bytes(item.destination, item.size, item.digest)
        rows.append({"source": str(item.source), "destination": str(item.destination),
                     "bytes": item.size, "sha256": item.digest,
                     "existed_before": existed, "action": action})
    return {"status": "PASS" if all(row["action"] != "missing" for row in rows) else "MISSING_CACHE",
            "restore_requested": restore, "files": rows,
            "restored_count": sum(row["action"] == "restored" for row in rows),
            "missing_count": sum(row["action"] == "missing" for row in rows)}


def load_module(name: str, path: Path) -> Any:
    """Load an existing read-only entry point without executing its CLI."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RecoveryError(f"cannot load verification entry point: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def no_processes_or_samples() -> Iterator[list[str]]:
    """Block subprocesses and both sampling entry routes during verification."""
    sys.path.insert(0, str(ROOT / "src"))
    from circuitpilot import task9_9_calibration_sampling as sampling
    from scipy.stats import qmc

    originals = subprocess.Popen, os.system, sampling.generate_partition, qmc.Sobol
    attempts: list[str] = []

    def forbidden(*args: Any, **kwargs: Any) -> None:
        attempts.append("forbidden_process_or_sample_generation")
        raise RecoveryError("file-only recovery forbids subprocesses and sample generation")

    subprocess.Popen = os.system = sampling.generate_partition = qmc.Sobol = forbidden
    try:
        yield attempts
    finally:
        subprocess.Popen, os.system, sampling.generate_partition, qmc.Sobol = originals


def check_final_freeze(path: Path, verification: dict[str, Any]) -> dict[str, Any]:
    """Bind recovery to the actual approved record, not just the old proposal."""
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != FINAL_FREEZE_SHA256:
        raise RecoveryError("approved final freeze record byte identity changed")
    record = json.loads(raw)
    if (record["definition"] != verification["definition"]
            or record["final_benchmark_hash"] != verification["final_benchmark_hash"]
            or record["status"] != "approved"
            or record["validation_status"] != "pending_independent_validation"
            or any(record[key] is not False for key in (
                "v3_adopted", "task10_authorized", "real_simulation_authorized",
                "real_ledger_initialization_authorized", "holdout_opening_authorized"))):
        raise RecoveryError("final freeze identity or approval boundary differs")
    return {"sha256": FINAL_FREEZE_SHA256, "final_benchmark_hash": record["final_benchmark_hash"],
            "validation_status": record["validation_status"]}


def verify_frozen_state() -> dict[str, Any]:
    """Run unchanged frozen verification and confirm no formal session exists."""
    with no_processes_or_samples() as attempts:
        verifier = load_module("recovery_frozen_verifier", ROOT / "scripts/task9_9_final_preparation.py")
        result = verifier.verify()  # Also forbids real ledger initialization.
        freeze = check_final_freeze(TASK / "final_freeze_preparation/final_freeze_record.json", result)
        state_path = TASK / "final_freeze_preparation/pre_execution_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        forbidden = [Path(state["binding"][key]) for key in ("ledger_path", "output_root")]
        forbidden += [TASK / "final_freeze_preparation" / name
                      for name in ("fresh_calibration.json", "sealed_holdout.json")]
        if any(path.exists() for path in forbidden):
            raise RecoveryError("formal samples/session already exist; review state instead of assuming preparation")
        from circuitpilot.task10_execution_guard import check_task10_execution_guard
        gate = check_task10_execution_guard().to_dict()
        if gate["allowed"]:
            raise RecoveryError("unexpected Task 10 release")
        if attempts:
            raise RecoveryError("verification attempted a prohibited operation")
        return {"status": "PASS", "frozen_verification": result, "actual_final_freeze": freeze,
                "task10_gate": gate,
                "formal_paths_absent": [str(path) for path in forbidden],
                "blocked_process_or_sample_attempts": len(attempts)}


def deployment_inventory() -> dict[str, Any]:
    """Describe frozen portability requirements, not readiness of another device."""
    path = TASK / "freeze_candidate_successor/environment_identity.json"
    environment = json.loads(path.read_text(encoding="utf-8"))
    rows = environment["files"] + [row for package in environment["packages"].values()
                                   for row in package["files"]]
    for row in rows:
        checked_bytes(Path(row["path"]), row["bytes"], row["sha256"])
    return {"status": "LOCAL_FILES_VERIFIED_EXTERNAL_DEVICE_UNVERIFIED",
            "environment_manifest": str(path), "manifest_sha256": sha256(path.read_bytes()).hexdigest(),
            "python": environment["python"], "host_identity": environment["host_identity"],
            "packages": {name: {"version": package["version"], "files": len(package["files"])}
                         for name, package in environment["packages"].items()},
            "file_count": len(rows), "total_bytes": sum(row["bytes"] for row in rows),
            "absolute_paths_required_by_frozen_verifier": True,
            "required_drives": sorted({Path(row["path"]).drive for row in rows}),
            "external_device_verified": False, "custody_ready": False,
            "samples_generated": False, "sealed_holdout_received": False,
            "next_step": "User prepares inaccessible independent device; run file-only identity preflight there."
            " Report mismatches; do not alter frozen hashes or generate samples."}


def report_path(value: Path) -> Path:
    """Limit new reports to the additive recovery directory and refuse overwrites."""
    path = value.absolute()
    plain_path(path)
    if path.suffix != ".json" or not path.resolve().is_relative_to(REPORT_ROOT.resolve()):
        raise RecoveryError("reports must be new JSON files inside recovery_preflight_20261028")
    if path.exists():
        raise RecoveryError("report already exists; preserve earlier evidence")
    return path


def main(argv: list[str] | None = None) -> int:
    """CLI with read-only defaults; return nonzero on missing files or failed checks."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("cache", "verify", "deployment"))
    parser.add_argument("--restore", action="store_true", help="restore only missing pinned cache files")
    parser.add_argument("--report", type=Path, required=True, help="new additive evidence JSON")
    args = parser.parse_args(argv)
    destination = report_path(args.report)  # Reject clobbering before any restoration.
    if args.restore and args.command != "cache":
        parser.error("--restore is only supported for cache")
    result: dict[str, Any] = {
        "schema_version": "task9_9_recovery_preflight_v1",
        "recorded_at_asia_shanghai": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "command": args.command, "restore_requested": args.restore,
        "tool_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "historical_environment_sha256": ENVIRONMENT_SHA256,
        "scope": "file_only_recovery_not_independent_validation",
        "real_ngspice_starts": 0, "samples_generated": 0, "real_ledger_initialized": False,
    }
    try:
        if args.command == "cache":
            files = load_cache_files(TASK / "phase_b", CACHE_ROOT, ENVIRONMENT_SHA256)
            result["result"] = recover_cache(files, restore=args.restore)
        elif args.command == "verify":
            result["result"] = verify_frozen_state()
        else:
            result["result"] = deployment_inventory()
        result["status"] = result["result"]["status"]
        code = 0 if result["status"] in {"PASS", "LOCAL_FILES_VERIFIED_EXTERNAL_DEVICE_UNVERIFIED"} else 2
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        result.update(status="FAIL", exception_type=type(exc).__name__, error=str(exc))
        code = 1
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
