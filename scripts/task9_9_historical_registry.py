"""Read-only historical OTA recovery; writes ONLY new preparation artifacts.

No simulator, sample generator, evaluator or execution ledger is instantiated.
Raw rendered points are retained separately from full-precision structured points.
"""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from math import log10
import os
from pathlib import Path
import re
import sqlite3
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
import yaml
from circuitpilot.task7_protocol import SEARCH_DIMENSIONS
from circuitpilot.task9_9_spec import canonical_parameters, digest, SPEC_DIRECTORY

DEST = SPEC_DIRECTORY / "final_freeze_preparation"
VERSION = "task9_9_historical_exclusion_registry_v1"
NAMES = {r[0] for r in SEARCH_DIMENSIONS}
SUFFIXES = (".json", ".jsonl", ".json.gz", ".jsonl.gz", ".csv", ".csv.gz", ".yaml", ".yml", ".cir", ".zip", ".sqlite3")
RUN_SCOPES = ("task7", "task7_calibration", "task7_probe", "task7_runner_probe",
              "task9_5_archives", "task9_5_feasibility", "task9_5_full_characterization",
              "task9_6_phase_b", "task9_7_phase_b_revision_2",
              "task9_7_phase_b_revision_2_recovery", "task9_equal_time_candidate_terminal_invalid_20260921")
PRUNED = {"models", "model_staging", "libs.ref", "__pycache__", "parent_snapshot"}


def hash_bytes(raw): return sha256(raw).hexdigest()


def unit(parameters):
    p = canonical_parameters(parameters)
    return [(log10(p[n]) - log10(lo)) / (log10(hi) - log10(lo)) if logarithmic
            else (p[n] - lo) / (hi - lo) for n, lo, hi, logarithmic in SEARCH_DIMENSIONS]


def dump_new(path, value):
    if not path.resolve().is_relative_to(DEST.resolve()): raise ValueError("new artifacts only")
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, sort_keys=True, indent=2, allow_nan=False); f.write("\n")


def task_label(source):
    found = re.findall(r"(?:task|Task)[_ ]?(\d+(?:[_\.]\d+)?)", source)
    return "Task " + found[0].replace("_", ".") if found else "Task 7 topology development/calibration"


class Recovery:
    def __init__(self):
        self.points = {}; self.records = []; self.errors = []; self.sources = []
        self.references = []; self.aliases = {}; self.counters = Counter(); self.content_cache = {}

    def add(self, parameters, source, location, sample_id, representation="structured_full_precision"):
        submitted = {k: parameters[k] for k in NAMES}
        try: p = canonical_parameters(submitted)
        except (TypeError, ValueError) as exc:
            self.errors.append({"source": source, "location": location, "issue": "unrecoverable_OTA_parameters", "detail": str(exc)})
            return
        h = digest(p); raw_hash = digest(submitted)
        self.aliases[raw_hash] = h; self.aliases[h] = h
        self.points.setdefault(h, {"parameters_hash": h, "parameters": p, "unit_coordinates": unit(p),
                                  "representations": [], "record_count": 0})
        point = self.points[h]; point["record_count"] += 1
        if representation not in point["representations"]: point["representations"].append(representation)
        self.records.append({"source": source, "historical_task": task_label(source), "sample_id": str(sample_id),
                             "location": location, "parameters_hash": h, "submitted_parameters_hash": raw_hash,
                             "representation": representation, "data_tier": "historical_or_development",
                             "independent_validation": False})

    def walk(self, value, source, pointer="$", sample_id="unspecified"):
        if isinstance(value, dict):
            sample_id = next((value[k] for k in ("design_id", "candidate_id", "sample_id", "id", "iteration", "sequence", "run_id")
                              if isinstance(value.get(k), (str, int)) and not isinstance(value.get(k), bool)), sample_id)
            if NAMES <= value.keys() and all(isinstance(value[k], (float, int)) for k in NAMES):
                self.add(value, source, pointer, sample_id)
            # Parameter-only references are reconciled after scanning all sources.
            for key in ("parameter_hash", "parameters_hash", "parameter_sha256"):
                h = value.get(key)
                if isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h):
                    self.references.append({"source": source, "location": pointer + "/" + key, "hash": h})
            for key, child in value.items(): self.walk(child, source, pointer + "/" + str(key), sample_id)
        elif isinstance(value, list):
            for i, child in enumerate(value): self.walk(child, source, f"{pointer}/{i}", sample_id)
        elif isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            try: child = json.loads(value)
            except (ValueError, TypeError): return
            self.walk(child, source, pointer + ":embedded_json", sample_id)

    def netlist(self, text, source):
        # Use the historical renderer's explicit 01v8 subcircuit W/L micrometre convention.
        devices = {}
        for match in re.finditer(r"(?im)^XM([1-7])\s+(.+)$", text):
            line = match.group(2)
            w = re.search(r"\bW=([-+0-9.eE]+)\b", line, re.I)
            l = re.search(r"\bL=([-+0-9.eE]+)\b", line, re.I)
            if w and l: devices[int(match.group(1))] = (float(w[1]) * 1e-6, float(l[1]) * 1e-6)
        if not devices: return
        if set(devices) != set(range(1, 8)):
            # Non-OTA differential amplifier / device fixtures are not twelve-dimensional OTA points.
            self.counters["non_OTA_or_partial_device_netlists"] += 1; return
        cc = re.search(r"(?im)^CC\s+stage1_out\s+vout\s+([-+0-9.eE]+)\s*$", text)
        vb = re.search(r"(?im)^VLOADBIAS\s+second_load_bias\s+0\s+DC\s+([-+0-9.eE]+)\s*$", text)
        if not cc or not vb or devices[1] != devices[2] or devices[3] != devices[4]:
            self.errors.append({"source": source, "issue": "unrecoverable_seven_device_OTA_netlist"}); return
        p = {}
        for i, role in ((1, "input_pair"), (3, "first_stage_load"), (5, "tail"), (6, "second_stage"), (7, "second_load")):
            p[f"{role}_width_m"], p[f"{role}_length_m"] = devices[i]
        p["compensation_capacitance_f"] = float(cc[1]); p["second_load_bias_v"] = float(vb[1])
        self.add(p, source, "$netlist_renderer_parameters", source.rsplit("/", 2)[-2], "rendered_12_significant_digit_recovery")

    def parse(self, name, raw, source):
        if name.endswith((".json.gz", ".jsonl.gz", ".csv.gz")):
            raw = gzip.decompress(raw); name = name[:-3]
        text = raw.decode("utf-8-sig")
        if name.endswith(".json"): self.walk(json.loads(text), source)
        elif name.endswith(".jsonl"):
            for i, line in enumerate(text.splitlines()):
                if line.strip(): self.walk(json.loads(line), source, f"$line/{i+1}", i+1)
        elif name.endswith((".yaml", ".yml")): self.walk(yaml.safe_load(text), source)
        elif name.endswith(".csv"):
            for i, row in enumerate(csv.DictReader(io.StringIO(text))):
                self.walk(row, source, f"$csv_row/{i+2}", row.get("iteration", i))
        elif name.endswith(".cir"): self.netlist(text, source)

    def file(self, path):
        source = path.relative_to(ROOT).as_posix(); before = len(self.records); raw = path.read_bytes()
        info = {"path": source, "bytes": len(raw), "sha256": hash_bytes(raw)}
        try:
            if path.suffix == ".zip":
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    infos = archive.infolist(); info["archive_members"] = len(infos); info["parameter_capable_members"] = []
                    for member in infos:
                        if member.is_dir() or not member.filename.endswith(SUFFIXES[:-2]): continue
                        if any(part in PRUNED for part in Path(member.filename).parts): continue
                        payload = archive.read(member)  # verifies each selected member's CRC; no extraction
                        child = source + "!" + member.filename
                        count = len(self.records); self.parse(member.filename, payload, child)
                        info["parameter_capable_members"].append({"path": member.filename, "bytes": len(payload),
                            "sha256": hash_bytes(payload), "recovered_records": len(self.records) - count})
            elif path.suffix == ".sqlite3":
                # Immutable read-only SQLite; no journals, reconciliation or initialization.
                connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
                try:
                    tables = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                    for table in tables:
                        quoted = '"' + table.replace('"', '""') + '"'
                        cursor = connection.execute("SELECT * FROM " + quoted); fields = [r[0] for r in cursor.description]
                        for i, row in enumerate(cursor): self.walk(dict(zip(fields, row)), source, f"$sqlite/{table}/{i}", i)
                finally: connection.close()
                if path.read_bytes() != raw: raise ValueError("read-only source changed while reading")
            else: self.parse(path.name, raw, source)
        except (ValueError, TypeError, UnicodeError, OSError, sqlite3.Error, zipfile.BadZipFile, yaml.YAMLError) as exc:
            self.errors.append({"source": source, "issue": "source_parse_failure", "detail": str(exc)})
        info["recovered_records"] = len(self.records) - before; self.sources.append(info)


def source_paths():
    # Frozen full-tree inventory covers ignored research evidence as well as tracked records.
    protected = json.loads((DEST / "protected_inventory.json").read_text(encoding="utf-8"))
    paths = {ROOT / r["path"] for r in protected["files"] if r["path"].endswith(SUFFIXES)}
    skipped = []; errors = []
    for scope in RUN_SCOPES:
        base = ROOT / "research_runs" / scope
        if not base.exists(): errors.append({"source": str(base), "issue": "expected_OTA_scope_missing"}); continue
        def failed(exc): errors.append({"issue": "unreadable_OTA_scope", "detail": str(exc)})
        for here, children, files in os.walk(base, onerror=failed):
            for child in children:
                if child in PRUNED: skipped.append(Path(here, child).relative_to(ROOT).as_posix())
            children[:] = [child for child in children if child not in PRUNED]
            for name in files:
                if name.endswith(SUFFIXES): paths.add(Path(here, name))
    # Repeated staging models and parent snapshots contain no new candidate selection;
    # exact model identity remains verified by the approved environment manifest.
    paths = {p for p in paths if not any(part in PRUNED for part in p.relative_to(ROOT).parts)}
    return sorted(paths), skipped, errors


def build():
    paths, skipped, errors = source_paths(); recovery = Recovery(); recovery.errors.extend(errors)
    for i, path in enumerate(paths):
        recovery.file(path)
        if (i+1) % 2000 == 0: print(f"read-only registry: {i+1}/{len(paths)} sources", flush=True)
    unresolved = [r for r in recovery.references if r["hash"] not in recovery.aliases]
    registry = {"schema_version": VERSION, "final_benchmark_hash": json.loads((DEST/"final_freeze_record.json").read_text())["final_benchmark_hash"],
                "complete": not recovery.errors and not unresolved, "sampling_allowed_by_registry": not recovery.errors and not unresolved,
                "canonical_parameters": "circuitpilot.task9_9_spec.canonical_parameters (unchanged)",
                "unit_mapping": "inverse of frozen task7_protocol.decode_unit_candidate", "near_exclusion_linf": 0.02,
                "distinct_registered_points": len(recovery.points), "recovered_source_records": len(recovery.records),
                "duplicate_source_records": len(recovery.records)-len(recovery.points),
                "points": [recovery.points[h] for h in sorted(recovery.points)], "records": recovery.records,
                "raw_parameter_hash_aliases": recovery.aliases}
    coverage = {"schema_version": VERSION, "registry_complete": registry["complete"],
                "sources_inspected": len(recovery.sources), "sources": recovery.sources,
                "errors": recovery.errors, "unresolved_parameter_references": unresolved,
                "pruned_model_or_parent_snapshot_directories": sorted(skipped), "counters": dict(recovery.counters),
                "search_scope": ["complete research/sky130/two_stage_ota frozen inventory including Git-ignored runs"]+
                                ["research_runs/"+s for s in RUN_SCOPES],
                "out_of_topology": "Tasks 1-6 RC/common-source/five-transistor differential-amplifier scopes do not encode this twelve-dimensional seven-device OTA",
                "test_temp_scopes_excluded": "pytest-task4*, task9_5_pytest_* are synthetic test scratch, not historical OTA experiments",
                "completeness_basis": "all parameter-capable source files and ZIP members in declared OTA scopes parsed, raw OTA netlists recovered, all parameter hash references resolved; any error or unresolved reference prevents completeness",
                "real_ngspice_starts": 0, "real_execution_ledger_initialized": False, "formal_samples_generated": 0}
    dump_new(DEST/"historical_exclusion_registry.json", registry)
    dump_new(DEST/"historical_registry_coverage.json", coverage)
    print(json.dumps({k: registry[k] for k in ("complete", "distinct_registered_points", "recovered_source_records", "duplicate_source_records")} | {
        "errors":len(recovery.errors), "unresolved_parameter_references":len(unresolved), "sources_inspected":len(recovery.sources)}, indent=2))


if __name__ == "__main__": build()
