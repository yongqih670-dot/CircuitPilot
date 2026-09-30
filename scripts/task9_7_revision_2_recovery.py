"""Approved controlled recovery of Task 9.7 revision-2 diagnostics."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import task9_7_revision_2_runner as base
from task9_7_revision_2_check import check_netlist, kcl_tolerance, render
from task9_7_revision_2_recovery_check import (
    NEW, check_rendered_splitter, check_template_equivalence, localization_netlist,
)
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.simulator import resolve_ngspice_executable
from circuitpilot.sky130_pvt import task9_runtime_paths
from circuitpilot.task9_6_v2_evaluator import FROZEN_TASK7_CONFIG
from circuitpilot.task9_7_revision_2_budget import PLAN_SHA256, REV
from circuitpilot.task9_7_revision_2_recovery_budget import (
    AUTH, OLD_LEDGER, RecoveryBudgetLedger, digest, required_exports, validate_measurement,
)
from circuitpilot.task9_protocol import CORNER_BY_ID

OLD = ROOT / "research_runs/task9_7_phase_b_revision_2"
OUT = ROOT / "research_runs/task9_7_phase_b_revision_2_recovery"
LEDGER = OUT / "ledger_recovery.jsonl"
ACT = "metering_coordinate_parser_preflight"
SIX = base.PREFLIGHT_CASES[:6]
TASK_FILES = (
    "research/sky130/two_stage_ota/task9_7/revision_2/recovery/recovery_authorization.json",
    "research/sky130/two_stage_ota/task9_7/revision_2/recovery/branch_current_splitter_gtail.cir.in",
    "research/sky130/two_stage_ota/task9_7/revision_2/recovery/CONTROLLED_RECOVERY_PROTOCOL.md",
    "scripts/task9_7_revision_2_recovery_check.py",
    "scripts/task9_7_revision_2_recovery.py",
    "src/circuitpilot/task9_7_revision_2_recovery_budget.py",
    "tests/test_task9_7_revision_2_recovery.py",
)


def verify_committed() -> str:
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all", "--", *TASK_FILES],
                               cwd=ROOT, text=True).strip():
        raise RuntimeError("recovery implementation or authorization is not committed")
    base._verify_committed_implementation()
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def verify_old_six(frozen: Any, executable: str) -> list[dict[str, Any]]:
    old_env = json.loads((OLD / "environment.json").read_text(encoding="utf-8"))
    if (old_env["plan_sha256"] != PLAN_SHA256 or
            old_env["ngspice_executable_sha256"] != digest(Path(executable)) or
            old_env["model_tree_sha256"] != frozen.circuit_config.model.model_sha256() or
            old_env["model_library_sha256"] != frozen.circuit_config.model.library_sha256()):
        raise RuntimeError("six-case environment/model identity changed")
    if digest(OLD_LEDGER) != json.loads(AUTH.read_text(encoding="utf-8"))["old_ledger_sha256"]:
        raise RuntimeError("old ledger changed")
    old_events = [json.loads(line) for line in OLD_LEDGER.read_text(encoding="utf-8").splitlines()]
    starts = {row["sequence"]: row for row in old_events if row["type"] == "start"}
    finishes = {row["sequence"]: row for row in old_events if row["type"] == "finish"}
    accepted = []
    for case_type, case_id, corner_id, kind in SIX:
        directory = OLD / "cases" / ACT / case_id
        result_path = directory / "result.json"
        result = json.loads(result_path.read_text(encoding="utf-8"))
        sequence = result["sequence"]
        if (case_type != "single" or starts[sequence]["case_id"] != case_id or
                finishes[sequence]["status"] != "success" or
                result["raw_sha256"] != base._raw_hashes(directory) or
                result["model_fragment_sha256"] != base._model_paths_and_hashes(
                    frozen.circuit_config.model, corner_id)):
            raise RuntimeError(f"old preflight case no longer reusable: {case_id}")
        archived_netlist = (directory / "circuit.cir").read_text(encoding="utf-8")
        archived_exports = [(directory / path.name, columns)
                            for path, columns in required_exports(archived_netlist)]
        validate_measurement(archived_netlist, directory / "ngspice.log", archived_exports)
        base._validate_preflight(result, corner_id=corner_id, kind=kind, case_type=case_type)
        accepted.append({"case_id": case_id, "sequence": sequence,
                         "result_sha256": digest(result_path), "raw_sha256": result["raw_sha256"],
                         "passed": True, "reused_from_immutable_old_run": True})
    return accepted


def _splitter_parsed(directory: Path) -> dict[str, Any]:
    text = (directory / "circuit.cir").read_text(encoding="utf-8")
    op, internal = base._parse_op_files(text, directory / "op.dat", directory / "device_op.dat")
    model = base.SINGLE_TYPES["nfet"]
    identities = (("xm1", ("d1", "g1", "s1", "0")),
                  ("xm2", ("d2", "g2", "s2", "0")),
                  ("xmt", ("td", "gtail", "0", "0")))
    devices = {name: base._device_record(name, model, nodes, op, internal)
               for name, nodes in identities}
    currents = [op[name] for name in ("i(VS1)", "i(VS2)", "i(VST)")]
    residual = -currents[0] - currents[1] + currents[2]
    tolerance = kcl_tolerance(currents)
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = base.TEMPERATURE.search(log)
    if match is None or not math.isfinite(float(match.group(1))):
        raise ValueError("applied branch temperature missing")
    return {"op": op, "devices": devices,
            "kcl": {"tail": {"residual_a": residual, "tolerance_a": tolerance}},
            "kcl_pass": abs(residual) <= tolerance,
            "reported_temperature_c": float(match.group(1)),
            "parser_version": "splitter_gtail_v1"}


def run_branch(ledger: RecoveryBudgetLedger, frozen: Any, executable: str, *,
               activity: str, case_id: str, corner_id: str, kind: str) -> dict[str, Any]:
    if kind not in ("splitter", "mirror"):
        raise ValueError("unapproved branch kind")
    directory = base._case_dir(activity, case_id)
    parser = _splitter_parsed if kind == "splitter" else base.parse_branch
    parser_args = () if kind == "splitter" else (kind,)
    prior = base._case_result_if_complete(ledger, activity, case_id, directory,
                                          parser, *parser_args)
    if prior is not None:
        return prior
    corner = CORNER_BY_ID[corner_id]
    hashes = base._model_paths_and_hashes(frozen.circuit_config.model, corner_id)
    template = NEW if kind == "splitter" else REV / "branch_diode_mirror.cir.in"
    try:
        with task9_runtime_paths(frozen.circuit_config.model, corner.process_corner, directory) as paths:
            text = render(template.read_text(encoding="utf-8"),
                          vdd_v=corner.vdd_v, temperature_c=corner.temperature_c,
                          invariant_path=paths.runtime_invariant,
                          nfet_corner_path=paths.runtime_corner,
                          pfet_corner_path=paths.runtime_pfet_corner,
                          op_output_path=paths.runtime_op,
                          device_output_path=paths.runtime_device)
            includes = (paths.runtime_invariant, paths.runtime_corner, paths.runtime_pfet_corner)
            if kind == "splitter":
                check_rendered_splitter(text, vdd_v=corner.vdd_v,
                                        temperature_c=corner.temperature_c, expected_includes=includes)
            else:
                check_netlist("mirror", text, vdd_v=corner.vdd_v,
                              temperature_c=corner.temperature_c, expected_includes=includes)
            Path(paths.runtime_netlist).write_text(text, encoding="utf-8")
            ledger.run(activity, case_id, paths.runtime_netlist, executable=executable,
                       log_path=paths.runtime_log)
        parsed = parser(directory, *parser_args)
        return base._store_completed_case(ledger, activity, case_id, directory, parsed, hashes)
    except BaseException as exc:
        base.atomic_json(directory / "failure.json", {"case_id": case_id,
            "error": f"{type(exc).__name__}: {exc}",
            "raw_sha256": base._raw_hashes(directory) if directory.exists() else {}})
        raise


def localize(ledger: RecoveryBudgetLedger, frozen: Any, executable: str) -> dict[str, Any]:
    case_id = "recovery_splitter_gt_expression_omitted"
    directory = base._case_dir(ACT, case_id)
    prior = base._case_result_if_complete(ledger, ACT, case_id, directory,
                                          parse_localization)
    if prior is not None:
        return prior
    corner_id = "tt__nominal"
    corner = CORNER_BY_ID[corner_id]
    hashes = base._model_paths_and_hashes(frozen.circuit_config.model, corner_id)
    try:
        with task9_runtime_paths(frozen.circuit_config.model, corner.process_corner, directory) as paths:
            text = render((REV / "branch_current_splitter.cir.in").read_text(encoding="utf-8"),
                          vdd_v=corner.vdd_v, temperature_c=corner.temperature_c,
                          invariant_path=paths.runtime_invariant,
                          nfet_corner_path=paths.runtime_corner,
                          pfet_corner_path=paths.runtime_pfet_corner,
                          op_output_path=paths.runtime_op,
                          device_output_path=paths.runtime_device)
            text = localization_netlist(text, vdd_v=corner.vdd_v,
                                        temperature_c=corner.temperature_c,
                                        expected_includes=(paths.runtime_invariant,
                                                           paths.runtime_corner,
                                                           paths.runtime_pfet_corner))
            Path(paths.runtime_netlist).write_text(text, encoding="utf-8")
            ledger.run(ACT, case_id, paths.runtime_netlist, executable=executable,
                       log_path=paths.runtime_log)
        parsed = parse_localization(directory)
        return base._store_completed_case(ledger, ACT, case_id, directory, parsed, hashes)
    except BaseException as exc:
        base.atomic_json(directory / "failure.json", {"case_id": case_id,
            "error": f"{type(exc).__name__}: {exc}",
            "raw_sha256": base._raw_hashes(directory) if directory.exists() else {}})
        raise


def parse_localization(directory: Path) -> dict[str, Any]:
    text = (directory / "circuit.cir").read_text(encoding="utf-8")
    op, internal = base._parse_op_files(text, directory / "op.dat", directory / "device_op.dat")
    log = (directory / "ngspice.log").read_text(encoding="utf-8", errors="replace")
    match = base.TEMPERATURE.search(log)
    if match is None or not math.isfinite(float(match.group(1))):
        raise ValueError("localization applied temperature missing")
    return {"op": op, "internal": internal,
            "reported_temperature_c": float(match.group(1))}


def compare_localization(localized: dict[str, Any], corrected: dict[str, Any]) -> dict[str, Any]:
    left = localized["parsed"]["op"]
    right = corrected["parsed"]["op"]
    comparisons = {}
    for name, value in left.items():
        difference = abs(value - right[name])
        tolerance = 1e-6 if name.startswith("v(") else max(1e-12, 1e-3 * abs(value))
        comparisons[name] = {"difference": difference, "tolerance": tolerance,
                             "passed": difference <= tolerance}
    for name, value in localized["parsed"]["internal"].items():
        # Relative ngspice tolerances can shift a few least-significant digits.
        other = corrected["parsed"]["devices"]
        instance, quantity = name.split("[", 1)
        device_name = instance.split(".")[1]
        observed = other[device_name]["model_internal"][quantity.rstrip("]")]
        difference = abs(value - observed)
        tolerance = max(1e-10, 1e-3 * abs(value))
        comparisons[name] = {"difference": difference, "tolerance": tolerance,
                             "passed": difference <= tolerance}
    if not all(row["passed"] for row in comparisons.values()):
        raise RuntimeError("corrected and localization circuit measurements differ")
    return comparisons


def preflight(ledger: RecoveryBudgetLedger, frozen: Any, executable: str) -> None:
    old = verify_old_six(frozen, executable)
    environment = {"schema_version": "task9_7_revision_2_recovery_environment_v1",
                   "old_environment_sha256": digest(OLD / "environment.json"),
                   "old_ledger_sha256": digest(OLD_LEDGER),
                   "authorization_sha256": digest(AUTH), "plan_sha256": PLAN_SHA256,
                   "implementation_commit": verify_committed(),
                   "python": sys.version, "platform": platform.platform(),
                   "ngspice_executable": executable,
                   "ngspice_executable_sha256": digest(Path(executable)),
                   "model_tree_sha256": frozen.circuit_config.model.model_sha256(),
                   "model_library_sha256": frozen.circuit_config.model.library_sha256()}
    env_path = OUT / "environment.json"
    if env_path.exists() and json.loads(env_path.read_text(encoding="utf-8")) != environment:
        raise RuntimeError("recovery environment changed on resume")
    base.atomic_json(env_path, environment)
    localized = localize(ledger, frozen, executable)
    corrected = run_branch(ledger, frozen, executable, activity=ACT,
                           case_id="pre_splitter_tt_nominal_corrected",
                           corner_id="tt__nominal", kind="splitter")
    base._validate_preflight(corrected, corner_id="tt__nominal", kind="splitter", case_type="branch")
    comparison = compare_localization(localized, corrected)
    mirror = run_branch(ledger, frozen, executable, activity=ACT,
                        case_id="pre_mirror_tt_nominal", corner_id="tt__nominal", kind="mirror")
    base._validate_preflight(mirror, corner_id="tt__nominal", kind="mirror", case_type="branch")
    cases = old + [{"case_id": corrected["case_id"], "sequence": corrected["sequence"], "passed": True},
                   {"case_id": mirror["case_id"], "sequence": mirror["sequence"], "passed": True}]
    base.atomic_json(OUT / "syntax_localization.json", {
        "old_failure_log_sha256": digest(OLD / "cases" / ACT / "pre_splitter_tt_nominal" / "ngspice.log"),
        "localized_case_sequence": localized["sequence"], "corrected_case_sequence": corrected["sequence"],
        "measurement_equivalence": comparison,
        "interpretation": "v(gt) wrdata expression implicated by controlled removal and node rename; electrical circuit unchanged"})
    base.atomic_json(OUT / "preflight_passed.json", {
        "schema_version": "task9_7_revision_2_recovery_preflight_v1",
        "cases": cases, "localization_sequence": localized["sequence"],
        "environment_sha256": digest(env_path), "ledger": ledger.summary()})


def checkpoint(ledger: RecoveryBudgetLedger, stage: str, error: str | None = None) -> None:
    base.atomic_json(OUT / "run_status.json", {"stage": stage, "error": error,
                     "authorization_sha256": digest(AUTH), "plan_sha256": PLAN_SHA256,
                     "v3_adopted": False, "task10_gate_open": False,
                     "ledger": ledger.summary()})
    base.atomic_json(OUT / "evidence_manifest.json", base._evidence_manifest())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "run"))
    args = parser.parse_args()
    base.OUT = OUT
    base._run_branch = run_branch
    check_template_equivalence()
    with RecoveryBudgetLedger(LEDGER) as ledger:
        if args.command == "status":
            print(json.dumps(ledger.summary(), indent=2))
            return
        executable = resolve_ngspice_executable("ngspice")
        if executable is None:
            raise RuntimeError("ngspice unavailable; no charged recovery start")
        frozen = load_experiment_config(FROZEN_TASK7_CONFIG)
        stage = "preflight"
        try:
            if not (OUT / "preflight_passed.json").is_file():
                preflight(ledger, frozen, executable)
            else:
                record = json.loads((OUT / "preflight_passed.json").read_text(encoding="utf-8"))
                if len(record["cases"]) != 8 or record["environment_sha256"] != digest(OUT / "environment.json"):
                    raise RuntimeError("recovery preflight certificate invalid")
            checkpoint(ledger, "preflight_passed")
            for stage, action in (
                ("calibration", base.calibration),
                ("branch_diagnostics", base.branch_diagnostics),
                ("rule_freeze", lambda *_: base.freeze_rule_or_no_rule()),
                ("holdout", base.holdout),
                ("best_design_op", base.best_design_op),
                ("fresh_performance_45", base.performance_retest),
            ):
                action(ledger, frozen, executable)
                checkpoint(ledger, stage + "_complete")
            stage = "finalize"
            finalize(ledger)
        except BaseException as exc:
            checkpoint(ledger, "stopped_at_" + stage, f"{type(exc).__name__}: {exc}")
            raise


def finalize(ledger: RecoveryBudgetLedger) -> None:
    expected = ("preflight_passed.json", "calibration_summary.json", "branch_summary.json",
                "rule_freeze.json", "holdout_summary.json", "best_design_op_summary.json",
                "performance_summary.json")
    missing = [name for name in expected if not (OUT / name).is_file()]
    if missing:
        raise RuntimeError(f"incomplete recovery diagnostics: {missing}")
    best = json.loads((OUT / "best_design_op_summary.json").read_text(encoding="utf-8"))
    performance = json.loads((OUT / "performance_summary.json").read_text(encoding="utf-8"))
    calibration = json.loads((OUT / "calibration_summary.json").read_text(encoding="utf-8"))
    holdout = json.loads((OUT / "holdout_summary.json").read_text(encoding="utf-8"))
    result = {"schema_version": "task9_7_revision_2_recovery_results_v1",
              "preflight_passed": True, "calibration_strata": calibration["strata"],
              "calibration_boundary_coverage_pass_count": calibration["coverage_pass_count"],
              "branch_cases": 30, "holdout_cases": len(holdout["cases"]),
              "best_15_corner_v2_op_region_pass_count": best["v2_op_region_pass_count"],
              "best_15_corner_model_range_verified_count": best["model_range_verified_count"],
              "fresh_performance_analyses": performance["fresh_analysis_count"],
              "fresh_measured_performance_pass": performance["all_frozen_performance_pass"],
              "frozen_v2_full_witness": performance["v2_full_witness"],
              "candidate_H1": "not_defined_no_independent_role_threshold",
              "candidate_counterfactual_full_classification": "undefined",
              "recommendation": "C_evidence_insufficient_for_complete_OTA_role_rule",
              "v3_adopted": False, "task10_gate_open": False, "ledger": ledger.summary()}
    base.atomic_json(OUT / "final_results.json", result)
    checkpoint(ledger, "complete")


if __name__ == "__main__":
    main()
