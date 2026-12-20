"""Read-only checks for the research snapshot and optional raw evidence."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TASK = ROOT / "research/sky130/two_stage_ota/task9_9"
FREEZE = TASK / "final_freeze_preparation"


def read(path):
    return json.loads(path.read_bytes())


def verify(stream, size, sha, label):
    digest = hashlib.sha256()
    total = 0
    while block := stream.read(1024 * 1024):
        digest.update(block)
        total += len(block)
    if total != size or digest.hexdigest() != sha:
        raise ValueError(f"Size or SHA-256 mismatch: {label}")


def check_file(path, size, sha):
    with path.open("rb") as stream:
        verify(stream, size, sha, path)


def registry():
    metadata = read(FREEZE / "historical_registry_completeness.json")
    for entry in metadata["source_archives"]:
        path = FREEZE / entry["archive_path"]
        check_file(path, entry["archive_bytes"], entry["archive_sha256"])
        with gzip.open(path) as stream:
            verify(stream, entry["original_bytes"], entry["original_sha256"], path)
    print(f"Verified {len(metadata['source_archives'])} compressed and original registries.")

    expected = {}
    with gzip.open(FREEZE / "historical_registry_coverage.json.gz") as stream:
        coverage = json.load(stream)["sources"]
    if len(coverage) != metadata["source_count"]:
        raise ValueError("Incomplete historical source list")
    closeout = read(TASK / "recovery_preflight_20261028/closeout.json")
    inventory = read(FREEZE / "protected_inventory.json")
    for group in (coverage, inventory["files"], closeout["files"]):
        for item in group:
            name = item["path"]
            identity = (item["bytes"], item["sha256"])
            if expected.setdefault(name, identity) != identity:
                raise ValueError(f"Conflicting inventories: {name}")
    return expected


def check_zip(path, info, pending):
    check_file(path, info["archive_bytes"], info["archive_sha256"])
    with ZipFile(path) as archive:
        members = archive.infolist()
        if (len(members) != info["source_files"]
                or sum(m.file_size for m in members) != info["source_bytes"]):
            raise ValueError(f"Incorrect source totals: {path}")
        count = 0
        for member in members:
            name = member.filename
            if name in pending:
                with archive.open(member) as stream:
                    verify(stream, *pending.pop(name), name)
                count += 1
    print(f"Verified {path.name} and {count} additional inventory entries.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, help="Directory of the six original ZIPs")
    parser.add_argument("--supplement", type=Path, help="Directory of the two supporting ZIPs")
    args = parser.parse_args()
    if args.supplement and not args.archives:
        parser.error("--supplement also requires --archives")

    pending = registry()
    total = len(pending)
    manifests = HERE / "manifests"
    for name in list(pending):
        if name.startswith("research_runs/task9_5_archives/") and name.endswith(".json"):
            path = manifests / Path(name).name
        elif (name.startswith("research_runs/") or
              ("/runs/" in name and "/cost_profile/runs/" not in name
               and any(f"/{task}/results/" in name for task in ("task8", "task9")))):
            continue
        else:
            path = ROOT / name
        check_file(path, *pending.pop(name))
    if total - len(pending) != 1372:
        raise ValueError(f"Unexpected checkout inventory size: {total - len(pending)}")
    print(f"Verified {total - len(pending)} repository entries.", flush=True)
    if args.archives:
        for manifest in sorted(manifests.glob("task*_archive_manifest.json")):
            info = read(manifest)
            path = args.archives / Path(info["archive_path"]).name
            if pending.pop(info["archive_path"]) != (info["archive_bytes"], info["archive_sha256"]):
                raise ValueError(f"Inconsistent archive record: {manifest}")
            check_zip(path, info, pending)
    if args.supplement:
        for name in ("supporting_runs", "excluded_task9_history"):
            info = read(manifests / (name + ".json"))
            check_zip(args.supplement / info["archive_path"], info, pending)
    expected_remaining = 0 if args.supplement else (34059 if args.archives else 369994)
    print(f"Checked {total - len(pending)}/{total} distinct paths. "
          f"Outside selected scope: {len(pending)}.")
    if len(pending) != expected_remaining:
        raise ValueError("Unexpected number of unverified paths")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, BadZipFile, KeyError) as error:
        sys.exit(f"Verification failed: {error}")
