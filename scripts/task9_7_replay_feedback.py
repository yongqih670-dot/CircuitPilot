"""Read-only Task 9.7 audit of saved Task 9.6 DE feedback; never simulates."""

from __future__ import annotations

from gzip import open as gzip_open
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

from scripts.task9_6_run_phase_b import _de_scalar


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "research/sky130/two_stage_ota/task9_6/search_candidate_index.json.gz"
FROZEN_INDEX_SHA256 = "9e5ca6fa73ad9c437fbbeffc38c3df911810349c435745b1fe251bd55ab9a07e"


def replay(index_path: Path = INDEX) -> dict:
    if sha256(index_path.read_bytes()).hexdigest() != FROZEN_INDEX_SHA256:
        raise ValueError("historical Task 9.6 candidate index hash mismatch")
    with gzip_open(index_path, "rt", encoding="utf-8") as stream:
        rows = json.load(stream)
    if len(rows) != 96 or [r["candidate_id"] for r in rows] != list(range(96)):
        raise ValueError("Task 9.6 candidate index is incomplete or reordered")
    de = rows[:64]
    if any(r["method"] != "de" or not r["feedback"]["partial_search_score"]["eligible"]
           for r in de):
        raise ValueError("unexpected DE method or ineligible saved feedback")

    def key(row: dict) -> tuple:
        return tuple(row["feedback"]["partial_search_score"]["ordering_key"])

    def scalar(row: dict) -> float:
        value = _de_scalar(row["feedback"])
        if value is None:
            raise ValueError("eligible feedback had no DE scalar")
        return value

    reversals = []
    for left, right in combinations(de, 2):
        if key(left) == key(right) or scalar(left) == scalar(right):
            continue
        if (key(left) < key(right)) != (scalar(left) < scalar(right)):
            reversals.append([left["candidate_id"], right["candidate_id"]])

    # The recorded prefix is common to both policies until the first divergent
    # target replacement. Do not replay later proposals as if they were generated
    # by the counterfactual optimizer: best1bin would be adaptive thereafter.
    targets = de[:8].copy()
    first_divergence = None
    for trial_index in range(8, 64):
        target_slot = (trial_index - 8) % 8
        trial, target = de[trial_index], targets[target_slot]
        scalar_accept = scalar(trial) <= scalar(target)
        tuple_accept = key(trial) <= key(target)
        if scalar_accept != tuple_accept:
            first_divergence = {
                "trial_candidate_id": trial_index,
                "target_slot": target_slot,
                "target_candidate_id": target["candidate_id"],
                "scalar_accept": scalar_accept,
                "tuple_accept": tuple_accept,
                "trial_ordering_key": list(key(trial)),
                "target_ordering_key": list(key(target)),
                "trial_scalar": scalar(trial),
                "target_scalar": scalar(target),
            }
            break
        if scalar_accept:
            targets[target_slot] = trial
    return {
        "schema_version": "task9_7_feedback_read_only_replay_v1",
        "de_rows": len(de),
        "local_rows": len(rows) - len(de),
        "recorded_pairwise_order_reversals": reversals,
        "first_common_prefix_target_decision_divergence": first_divergence,
        "later_counterfactual_trajectory_status": "unknown_not_replayed",
    }


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2, sort_keys=True))
