"""Phase-A-only structural checks; these tests never call ngspice."""

import json
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/sky130/two_stage_ota/task9_7/execution_plan.json"
FROZEN_PHASE_A_PLAN_SHA256 = "671eab40f935e7711554d364403c74d46fc4bb147d09594b149a72eef761dcd9"


def test_phase_b_is_closed_and_task10_remains_closed() -> None:
    assert sha256(PLAN.read_bytes()).hexdigest() == FROZEN_PHASE_A_PLAN_SHA256
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    assert plan["phase_b_approved"] is False
    assert plan["simulation_allowed_now"] is False
    assert plan["benchmark_v3_adopted"] is False
    assert plan["task10_gate_open"] is False
    assert plan["simulator_starts_in_phase_a"] == 0
    assert plan["auto_extend_budget"] is False


def test_calibration_holdout_split_and_budgets_are_exact() -> None:
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    calibration = plan["calibration"]
    holdout = plan["holdout"]
    assert calibration["process_count"] == (2 * 5 * 3
                                             * len(calibration["geometry_w_l_um"])
                                             * len(calibration["oriented_gate_drain_v"])) == 720
    assert holdout["process_count"] == (2 * 5 * 3
                                         * len(holdout["geometry_w_l_um"])
                                         * len(holdout["oriented_gate_drain_v"])) == 180
    assert set(map(tuple, calibration["geometry_w_l_um"])).isdisjoint(
        set(map(tuple, holdout["geometry_w_l_um"])))
    assert set(map(tuple, calibration["oriented_gate_drain_v"])).isdisjoint(
        set(map(tuple, holdout["oriented_gate_drain_v"])))
    allocations = plan["activity_process_allocations"]
    assert sum(allocations.values()) == plan["allocated_maximum_ngspice_processes"] == 1070
    assert (plan["global_limits"]["maximum_ngspice_processes"] - sum(allocations.values())
            == plan["unallocated_global_process_slack_not_spendable_without_new_approval"] == 30)
    assert allocations["best_full_design_fresh_15_corner_device_op"] == 15
    assert allocations["optional_fresh_full_45_analysis_performance"] == 45
    assert holdout["open_results_only_after_candidate_rule_code_tests_and_hash_frozen"] is True
