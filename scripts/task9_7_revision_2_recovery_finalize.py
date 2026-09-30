"""Audit and losslessly archive the completed controlled-recovery evidence."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "research_runs/task9_7_phase_b_revision_2_recovery"
OLD = ROOT / "research_runs/task9_7_phase_b_revision_2/ledger.jsonl"
REV = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2"
AUTH = REV / "recovery/recovery_authorization.json"
ARCHIVE = REV / "recovery/evidence/phase_b_controlled_recovery.zip"


def sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def read(name: str) -> dict:
    return json.loads((RUN / name).read_text(encoding="utf-8"))


def audit() -> tuple[list[dict], dict]:
    authorization = json.loads(AUTH.read_text(encoding="utf-8"))
    if (sha(OLD) != authorization["old_ledger_sha256"] or
            sha(REV / "execution_plan_revision_2.json") != authorization["old_plan_sha256"]):
        raise RuntimeError("frozen ledger or plan changed")
    old = [json.loads(line) for line in OLD.read_text(encoding="utf-8").splitlines()]
    new = [json.loads(line) for line in (RUN / "ledger_recovery.jsonl").read_text(encoding="utf-8").splitlines()]
    starts = {row["sequence"]: row for row in old + new if row["type"] == "start"}
    finishes = {row["sequence"]: row for row in old + new if row["type"] == "finish"}
    if (set(starts) != set(range(1, len(starts) + 1)) or set(starts) != set(finishes) or
            any(row["process_status"] != "success" or row["measurement_status"] != "success"
                for row in new if row["type"] == "finish")):
        raise RuntimeError("new process/measurement ledger incomplete or failed")
    counts = Counter(row["activity"] for row in starts.values())
    if (len(starts) > 1013 or counts["metering_coordinate_parser_preflight"] > 11 or
            sum(row["activity"] == "metering_coordinate_parser_preflight" for row in new
                if row["type"] == "start") > 4 or
            sum(row["charged_seconds"] for row in finishes.values()) > 3600):
        raise RuntimeError("recovery budget exceeded")
    if read("run_status.json")["stage"] != "complete":
        raise RuntimeError("run not complete")
    preflight = read("preflight_passed.json")
    calibration, branch, holdout = (read(name) for name in
        ("calibration_summary.json", "branch_summary.json", "holdout_summary.json"))
    best, performance = (read(name) for name in
        ("best_design_op_summary.json", "performance_summary.json"))
    if (len(preflight["cases"]) != 8 or calibration["strata"] != 60 or
            len(branch["cases"]) != 30 or len(holdout["cases"]) != 180 or
            len(best["corners"]) != 15 or performance["fresh_analysis_count"] != 45 or
            sha(RUN / "rule_freeze.json") != (RUN / "rule_freeze.sha256").read_text().strip()):
        raise RuntimeError("required run matrix or rule seal incomplete")
    if {row["corner_id"] for row in best["corners"]} != {row["corner_id"] for row in performance["corners"]}:
        raise RuntimeError("OP/performance corners differ")
    manifest = read("evidence_manifest.json")
    entries = manifest["files"]
    if (manifest["file_count"] != len(entries) or
            manifest["total_bytes"] != sum(row["bytes"] for row in entries) or
            len({row["path"] for row in entries}) != len(entries)):
        raise RuntimeError("evidence manifest count/size/uniqueness failure")
    for row in entries:
        path = RUN / row["path"]
        if not path.is_file() or path.stat().st_size != row["bytes"] or sha(path) != row["sha256"]:
            raise RuntimeError(f"evidence hash/size mismatch: {row['path']}")
    excluded = {"ledger.lock", "evidence_manifest.json"}
    actual = {path.relative_to(RUN).as_posix() for path in RUN.rglob("*") if path.is_file()
              and path.name not in excluded}
    if actual != {row["path"] for row in entries}:
        raise RuntimeError("unmanifested raw evidence file")
    return entries, {"starts": len(starts), "counts": dict(counts),
                     "simulator_seconds": sum(row["charged_seconds"] for row in finishes.values()),
                     "v2_op_pass_count": best["v2_op_region_pass_count"],
                     "fresh_performance_pass": performance["all_frozen_performance_pass"],
                     "v2_full_witness": performance["v2_full_witness"]}


def main() -> None:
    entries, summary = audit()
    if ARCHIVE.exists():
        raise RuntimeError("evidence ZIP already exists; do not overwrite")
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(ARCHIVE, "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for row in entries:
            archive.write(RUN / row["path"], row["path"])
        archive.write(RUN / "evidence_manifest.json", "evidence_manifest.json")
    with ZipFile(ARCHIVE) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("evidence ZIP CRC failure")
        if set(archive.namelist()) != {row["path"] for row in entries} | {"evidence_manifest.json"}:
            raise RuntimeError("evidence ZIP member inventory differs")
        for row in entries:
            if sha256(archive.read(row["path"])).hexdigest() != row["sha256"]:
                raise RuntimeError(f"archive member content differs: {row['path']}")
    print(json.dumps({**summary, "archive_path": str(ARCHIVE),
                      "archive_sha256": sha(ARCHIVE), "archive_bytes": ARCHIVE.stat().st_size,
                      "archive_members": len(entries) + 1}, indent=2))


if __name__ == "__main__":
    main()
