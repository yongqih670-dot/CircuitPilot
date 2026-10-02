"""Read-only development replay; incomplete historical traces stay unknown."""

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
from circuitpilot.task9_9_model_validity import bias_evidence
from circuitpilot.task9_9_spec import ROOT, load_requirements

ARCHIVE = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2/recovery/evidence/phase_b_controlled_recovery.zip"
ARCHIVE_HASH = "22833157676ce72e89005220853e2e6b526362289b8c734e110532f3c60f5c6d"


def replay_development(archive_path: Path = ARCHIVE) -> dict:
    if sha256(archive_path.read_bytes()).hexdigest() != ARCHIVE_HASH:
        raise ValueError("development evidence archive identity changed")
    spec = load_requirements()
    records = []
    below = []
    with ZipFile(archive_path) as archive:
        performance = json.loads(archive.read("performance_summary.json"))
        manifest = json.loads(archive.read("evidence_manifest.json"))
        for entry in manifest["files"]:
            content = archive.read(entry["path"])
            if len(content) != entry["bytes"] or sha256(content).hexdigest() != entry["sha256"]:
                raise ValueError(f"archive member differs from manifest: {entry['path']}")
        for corner in CANONICAL_CORNER_ORDER:
            prefix = f"cases/best_full_design_fresh_15_corner_device_op/best_op_{corner}/"
            raw = json.loads(archive.read(prefix + "result.json"))
            for name, expected in raw["raw_sha256"].items():
                if sha256(archive.read(prefix + name)).hexdigest() != expected:
                    raise ValueError("OP raw file mismatch")
            parsed = raw["parsed"]
            model = {role: {**device["model_internal_raw"], "id": device["model_id_raw_a"]}
                     for role, device in parsed["devices"].items()}
            devices = bias_evidence(parsed["node_voltages_v"], model)
            device_passes = []
            for role, device in devices.items():
                values = device["model"]
                if not device["diagnostics"]["vgs_gt_vth"]:
                    below.append({"corner_id": corner, "role": role, "id_a": values["id"],
                                  "gm_s": values["gm"], "vgs_minus_vth_v": device["diagnostics"]["vgs_minus_vth"]})
                device_passes.append(values["gm"] > 0 and values["gds"] >= 0 and values["vds"] >= 0
                    and values["vdsat"] >= 0 and values["vds"] + spec["device_operating_hard_constraints"]["saturation_tolerance_v"] >= values["vdsat"])
            trans_prefix = f"performance/{corner}/transient/"
            transient_header = archive.read(trans_prefix + "data.dat").decode().splitlines()[0].split()
            node_records = {role: device["coordinates"]["signed_v"] for role, device in devices.items()}
            records.append({"corner_id": corner, "v2_op_region_pass": parsed["v2_op_region_pass"],
                "candidate_op_device_contract_counterfactual_pass": all(device_passes),
                "op_model_range_pass": all(row["range"]["model_range_valid"] for row in devices.values()),
                "external_signed_biases_v": node_records, "transient_saved_columns": transient_header,
                "ac_bias_model_valid": None, "transient_model_range_valid": None,
                "missing_evidence": ["independent_AC_DC_bias_export", "all_seven_MOS_transient_terminal_trajectories"]})
    return {"schema_version": "task9_9_development_read_only_replay_v1",
        "data_tier": "development", "development_sample": True, "new_ngspice_processes": 0,
        "archive_sha256": ARCHIVE_HASH, "archive_members_verified": len(manifest["files"]),
        "known_best_parameter_hash": json.loads((ROOT / "research/sky130/two_stage_ota/task9_7/execution_plan.json").read_text())["parent_task9_6_best_parameter_sha256"],
        "unchanged_v2_pass_corners": sum(row["v2_op_region_pass"] for row in records),
        "historical_fresh_performance_pass_corners": sum(row["measured_performance_pass"] for row in performance["corners"]),
        "counterfactual_OP_device_contract_pass_corners": sum(row["candidate_op_device_contract_counterfactual_pass"] for row in records),
        "op_model_range_pass_device_records": sum(row["op_model_range_pass"] * 7 for row in records),
        "below_threshold_records": below, "corners": records,
        "candidate_full_evaluation_status": "missing_evidence", "candidate_full_coverage_status": "complete",
        "candidate_full_feasibility_status": "undetermined", "exact_robust_violation": None,
        "independent_v3_witness": False,
        "scope": "semantic_OP_counterfactual_and_missing_evidence_audit_not_new_validation"}
