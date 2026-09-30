"""No-simulator regression checks for Task 9.7 implementation review."""

from scripts.task9_7_replay_feedback import replay
from scripts.task9_6_run_phase_b import _local_proposals, PROPOSALS, TRACKED, read_json


def test_saved_de_feedback_has_order_reversal_and_first_decision_divergence() -> None:
    result = replay()
    assert result["de_rows"] == 64
    assert result["local_rows"] == 32
    assert len(result["recorded_pairwise_order_reversals"]) == 6
    assert [3, 20] in result["recorded_pairwise_order_reversals"]
    divergence = result["first_common_prefix_target_decision_divergence"]
    assert divergence["trial_candidate_id"] == 13
    assert divergence["target_candidate_id"] == 5
    assert divergence["scalar_accept"] is False
    assert divergence["tuple_accept"] is True
    assert result["later_counterfactual_trajectory_status"] == "unknown_not_replayed"


def test_local_proposals_are_deterministic_two_coordinate_fixed_anchor_moves() -> None:
    anchor_index = read_json(TRACKED / "sensitivity_analysis.json")["best_five_corner_candidate_index"]
    anchor = read_json(PROPOSALS)["candidates"][anchor_index]["parameters"]
    proposals = _local_proposals()
    assert proposals == _local_proposals()
    assert len(proposals) == 32
    assert all(sum(value != anchor[name] for name, value in row.items()) == 2
               for row in proposals)
