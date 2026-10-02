"""Build review artifacts only; never authorize execution or generate OTA samples."""
from __future__ import annotations

from hashlib import sha256
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT/"src"))
from circuitpilot.task7_protocol import SEARCH_DIMENSIONS, TASK7_COMPONENT_HASHES, task7_component_hashes
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, candidate_identity_hash, digest, semantic_hashes, load_requirements
from circuitpilot.task9_9_calibration_protocol import contract
from circuitpilot.task9_9_calibration_fixtures import fixture_cases, render_fixture, check_connections
from circuitpilot.task9_9_calibration_session import host_identity, VERSION

DEST = SPEC_DIRECTORY/"freeze_candidate_successor"
NEW_SOURCES = ["src/circuitpilot/task9_9_calibration_"+n+".py" for n in
               ("protocol", "session", "sampling", "fixtures", "entry", "resolution")] + [
    "scripts/task9_9_prepare_freeze.py", "scripts/task9_9_calibration.py", "scripts/task9_9_freeze_audit.py",
    "tests/test_task9_9_calibration_readiness.py", "tests/test_task9_9_freeze_integration.py"]


def write(path, payload):
    """Only this new, unapproved preparation directory may be rebuilt during this task."""
    path = path.resolve()
    if not path.is_relative_to(DEST.resolve()): raise RuntimeError("not a new preparation artifact")
    content = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True, indent=2, allow_nan=False)+"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def record(path):
    path = Path(path)
    raw = path.read_bytes()
    return {"path": str(path.resolve()), "bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def proposed_plan():
    cohorts = {
        "fixture_calibration": {"main_processes": 18, "retry_processes": 1, "op": 19, "ac": 0, "transient": 0,
                                "simulator_seconds": 180, "wall_seconds": 900, "retry_analyses": ["op"]},
        "ota_calibration": {"main_processes": 360, "retry_processes": 1, "op": 241, "ac": 121, "transient": 120,
                            "simulator_seconds": 2400, "wall_seconds": 5400, "retry_analyses": ["ac"]},
        "ota_holdout": {"main_processes": 180, "retry_processes": 1, "op": 120, "ac": 60, "transient": 61,
                        "simulator_seconds": 1020, "wall_seconds": 3600, "retry_analyses": ["transient"]}}
    return {"schema_version": "task9_9_calibration_holdout_plan_v1", "status": "proposal_only",
            "new_simulation_authorized": False, "generation_authorized": False,
            "v3_adopted": False, "task10_authorized": False, "github_push_authorized": False,
            "historical_B1_outcome_unchanged": True,
            "budget": {"main_processes": 558, "retry_processes": 3, "op": 380, "ac": 181, "transient": 181,
                       "simulator_seconds": 3600, "wall_seconds": 10800, "timeout_seconds": 30,
                       "automatic_retries": 0, "cohorts": cohorts},
            "main_only_totals": {"processes": 558, "op": 378, "ac": 180, "transient": 180},
            "maximum_processes_including_nontransferable_reserves": 561,
            "budget_accounting": {"failed_and_retry_attempts_charged": True, "cleanup_time_included": True,
                "unknown_runtime_is": None, "unknown_runtime_blocks_execution": True, "reserve_transfer_allowed": False,
                "wall_starts": "first_session_creation_persisted_in_ledger_not_reset_on_resume",
                "cohort_wall_starts": "first_durable_reservation_for_that_cohort_including_manual_wait",
                "retry_requires": "specific_user_approval_for_confirmed_temporary_host_IO_only",
                "maximum_identical_retries_per_case": 1, "process_slots_unstarted": "retained_actual_cost_zero_only_if_confirmed"},
            "stages": [{"purpose": "fixture_calibration", "count": 18, "evaluation_mode": "full", "analyses": ["op"],
                        "cases": fixture_cases()},
                       {"purpose": "ota_calibration", "count": 8, "evaluation_mode": "full", "target_type": "ordinary_calibration",
                        "partition": "fresh_calibration", "generator": "scipy.stats.qmc.Sobol", "scramble": True,
                        "seed": 9909001, "base2_exponent": 3},
                       {"purpose": "ota_holdout", "count": 4, "evaluation_mode": "full", "target_type": "ordinary_calibration",
                        "partition": "sealed_holdout", "generator": "scipy.stats.qmc.Sobol", "scramble": True,
                        "seed": 9909002, "base2_exponent": 2}],
            "sampling": {"generation_order": ["fresh_calibration", "sealed_holdout"],
                "generation_after_final_freeze_only": True, "map": "task7_protocol.decode_unit_candidate",
                "dimensions": list(SEARCH_DIMENSIONS), "corner_order": list(CANONICAL_CORNER_ORDER),
                "analysis_order": ["op", "ac", "transient"], "result_driven_redraw": False,
                "near_duplicate_unit_linf_radius": 0.02, "duplicate_or_derived": "quarantine_entire_generated_batch_stop_no_redraw",
                "forbidden_registry": "all_recoverable_historical_development_OTA_parameters_plus_cross_partition_generated_samples",
                "incomplete_registry": "stop_before_generation"},
            "holdout": {"seal": "encrypted_payload_sha256_commitment_before_any_calibration_measurement",
                "key_custodian": "user_or_independent_custodian_not_calibration_runner",
                "open_conditions": ["separate_holdout_execution_approval", "fixture_checks_pass", "ota_calibration_coverage_sufficient",
                                    "unchanged_final_freeze_and_rules", "no_unresolved_costs_or_global_anomaly"],
                "unapproved_exposure": "invalidate_independence_no_reseal_as_same_holdout",
                "rule_or_code_change_after_exposure": "invalidate_holdout_for_changed_identity_new_plan_and_approval_required"},
            "coverage": {"fixtures": "all_18_expected_checks_and_KCL_coordinate_temperature_identity_checks",
                "ota_each_partition": {"valid_corner_analysis_cells_required": 45,
                    "minimum_complete_model_valid_full_evaluations": 1,
                    "all_planned_steps_terminal_or_linked_not_run": True,
                    "any_unresolved_global_error_blocks": True,
                    "no_required_feasible_fraction_or_positive_negative_ratio": True},
                "insufficient": "report_insufficient_stop_no_redraw_no_forced_samples_no_holdout_open_after_calibration_failure"},
            "later_gates": ["independent_discovery_separately_approved", "fresh_full_witness", "positive_hierarchical",
                            "six_neighborhood_paired_full_hierarchical", "naturally_available_boundary_paired_checks",
                            "task10_separate_approval"], "old_7140_process_proposal_authorized": False}


def capture_environment():
    experiment = load_experiment_config(ROOT/"research/sky130/two_stage_ota/task7_frozen.yaml")
    config = experiment.circuit_config
    if task7_component_hashes(experiment) != TASK7_COMPONENT_HASHES: raise RuntimeError("frozen model components changed")
    primitive = config.model.pdk_root/"libs.ref/sky130_fd_pr/spice"
    paths = [config.model.invariant_path, config.model.model_library, config.model.nodeinfo_path]
    for process in ("tt", "ss", "ff", "fs", "sf"):
        for polarity in ("nfet", "pfet"):
            for suffix in ("corner", "pm3"):
                paths.append(primitive/f"sky130_fd_pr__{polarity}_01v8__{process}.{suffix}.spice")
    executable = ROOT/"tools/ngspice/bin/ngspice_con.exe"
    if record(executable)["sha256"] != load_requirements()["configuration"]["executable_hash"]:
        raise RuntimeError("executable changed")
    paths += [p for p in executable.parent.iterdir() if p.is_file() and p.suffix.lower() in {".exe", ".dll"}]
    paths.append(Path(sys.executable))
    for base in (Path(sys.base_prefix), Path(sys.base_prefix)/"DLLs"):
        paths += [p for p in base.glob("*.dll") if p.is_file()]
    packages = {}
    for package, module in (("numpy", "numpy"), ("scipy", "scipy"), ("PyYAML", "yaml")):
        directory = Path(importlib.util.find_spec(module).origin).parent
        directories = [directory, directory.with_name(module+".libs")]
        files = [record(p) for base in directories for p in base.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix in {".py", ".pyd", ".dll"}]
        packages[package] = {"version": importlib.metadata.version(package), "files": sorted(files, key=lambda r:r["path"])}
    return {"schema_version": "task9_9_file_only_environment_v1", "python": sys.version, "host_identity": host_identity(),
            "executable_path": str(executable), "executable_hash": record(executable)["sha256"],
            "component_hashes": TASK7_COMPONENT_HASHES, "files": sorted([record(p) for p in set(paths)], key=lambda r:r["path"]),
            "packages": packages, "ngspice_version_probes": 0,
            "limitation": "file identity is not evidence of successful real execution or real OS fault cleanup"}


def build():
    if (DEST/"final_freeze_approval.json").exists(): raise RuntimeError("no rebuilding an approved final identity")
    plan = proposed_plan()
    assert plan["main_only_totals"] == {"processes": 18+12*15*3, "op": 18+12*15*2, "ac": 12*15, "transient": 12*15}
    write(DEST/"execution_contract.json", contract())
    write(DEST/"calibration_holdout_plan.json", plan)
    env = capture_environment(); write(DEST/"environment_identity.json", env)
    template_paths = ("models/invariant.spice", "models/nfet.corner.spice", "models/pfet.corner.spice")
    fixture_rows = []
    for case in fixture_cases():
        text = render_fixture(case, template_paths); check_connections(case, text, template_paths)
        name = f"fixtures/{case['id']}.cir"; write(DEST/name, text)
        fixture_rows.append({"id": case["id"], "path": name, "sha256": sha256(text.encode()).hexdigest(), "connection_check": "PASS"})
    write(DEST/"fixture_templates_manifest.json", {"status": "unexecuted_fixed_fixture_templates", "templates": fixture_rows,
                                                 "new_real_processes": 0, "new_OTA_samples_generated": 0})
    parent = candidate_identity_hash()
    controls = {"version": "task9_9_time_and_acceptance_v2", "status": "proposal_only",
        "single_process_interval": "before_backend_start_through_PID_record_and_wait_including_cleanup",
        "wait_timeout": "30_minus_elapsed_start_and_PID_interval",
        "prelaunch_room": "global_and_active_cohort_elapsed_plus_30_lte_original_cap_recheck_after_prepare_identity",
        "actual_overrun": "charge_unclipped_and_global_halt", "unknown_runtime": "unresolved_no_release_no_launch",
        "stage_lifecycle": ["active", "completed", "terminated"],
        "stage_end": "durable_fixed_schedule_resolved_or_global_halt_not_report_time",
        "manual_wait": "counts_until_completion_or_termination_reopen_keeps_original_start",
        "global_clock": "durable_session_creation_never_reset_end_at_completed_plan_or_termination",
        "acceptance_resolution": "task9_9_analysis_resolution_v2",
        "retry": "one_specific_approved_receipt_bound_identical_host_IO_retry_per_nontransferable_cohort_reserve",
        "all_attempts": "permanently_preserved_and_individually_billed",
        "model_rejected_after_valid_prefix": "model_invalid_physical_undetermined_no_exact_linked_not_run",
        "cli_review_paths": ["--review-record", "--retry-record", "--model-clearance-record", "--holdout-open-record"],
        "automatic_retry": False, "new_simulation_authorized": False}
    write(DEST/"time_and_acceptance_contract.json", controls)
    artifacts = ["execution_contract.json", "calibration_holdout_plan.json", "environment_identity.json", "fixture_templates_manifest.json",
                 "time_and_acceptance_contract.json", "parent_preservation.json"]
    parent_outer = json.loads((SPEC_DIRECTORY/"freeze_candidate/freeze_candidate_manifest.json").read_text())
    definition = {"schema_version": "task9_9_freeze_review_candidate_v2", "status": "implementation_candidate_not_final_freeze",
        "parent_commit": "9a7492bac05d7c750f0636d5b827d22b8934bc0a",
        "parent_implementation_candidate_hash": parent_outer["implementation_candidate_hash"], "engine_candidate_hash": parent,
        "parent_B2_proposal_hash": digest(json.loads((SPEC_DIRECTORY/"phase_b_2/prospective_acceptance_protocol.json").read_text())),
        "physical_definition": semantic_hashes(), "physical_requirements_changed": False,
        "frozen_engine_component": "A/B0 evaluator/parser/physical rules remain pinned to parent; outer session identity is new",
        "implementation_files": [{"path": p, "sha256_utf8_lf": sha256((ROOT/p).read_text(encoding="utf-8").replace("\r\n", "\n").encode()).hexdigest()} for p in NEW_SOURCES],
        "artifacts": [{"path": p, "sha256_bytes": sha256((DEST/p).read_bytes()).hexdigest()} for p in artifacts],
        "final_benchmark_hash": None, "v3_adopted": False, "simulation_authorized": False, "task10_authorized": False}
    identity = digest(definition)
    write(DEST/"freeze_candidate_manifest.json", {**definition, "implementation_candidate_hash": identity})
    from task9_9_calibration import expected_final_definition
    prospective_final = expected_final_definition({**definition, "implementation_candidate_hash": identity}, env, plan)
    write(DEST/"final_definition_template.json", {"status": "proposal_only", "approved": False,
        "definition": prospective_final, "proposed_definition_sha256_not_approved_final_hash": digest(prospective_final),
        "final_benchmark_hash": None, "note": "create a NEW approval/freeze record only after explicit user approval"})
    write(DEST/"authorization_template.json", {"status": "proposal_only", "real_simulation_authorized": False,
        "final_definition_approved": False, "generation_authorized": False, "allow_local_model_rejection": False,
        "binding": {"implementation_candidate_hash": identity, "engine_candidate_hash": parent,
            "final_benchmark_hash": None, "plan_byte_hash": sha256((DEST/"calibration_holdout_plan.json").read_bytes()).hexdigest(),
            "plan_semantic_hash": digest(plan), "environment_hash": digest(env), "runner_version": VERSION,
            "ledger_path": None, "output_root": None}, "approval_record_id": None,
        "approved_item_hashes": [], "approved_purposes": [], "holdout_execution_authorized": False,
        "note": "fill only in NEW independently approved record after final freeze; never overwrite frozen proposal"})
    write(DEST/"holdout_opening_template.json", {"status": "proposal_only", "holdout_execution_authorized": False,
        "binding": None, "approval_record_id": None, "calibration_report_path": None, "calibration_report_hash": None,
        "ciphertext_payload_sha256": None, "plaintext_samples_sha256": None, "custodian_identity": None,
        "seal_intact": False, "seal_precedes_calibration_results": False, "approved_item_hashes": []})
    for name, fields in {
        "retry_approval_template.json": {"retry_of": None, "classification": "confirmed_temporary_host_io", "evidence_hash": None},
        "model_clearance_template.json": {"run_id": None, "systemic_assessment": "candidate_local_only", "evidence_hash": None},
        "manual_review_template.json": {"run_id": None, "assessment": None, "evidence_hash": None}
    }.items():
        write(DEST/name, {"status": "proposal_only", "binding": None, "approval_record_id": None, **fields})
    print(json.dumps({"implementation_candidate_hash": identity, "main_processes": 558, "maximum_with_reserves": 561,
                      "ngspice_starts": 0, "OTA_samples_generated": 0}, indent=2))


if __name__ == "__main__": build()
