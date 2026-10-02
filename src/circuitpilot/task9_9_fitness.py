"""Exact truth comparator and explicitly biased partial search ordering, v1."""

from __future__ import annotations

from math import inf, isfinite
from typing import Any, Mapping

from circuitpilot.task9_9_spec import constraint_ids, semantic_hashes


class ExactFitnessComparator:
    version = "exact_fitness_v1"

    @staticmethod
    def eligible(result: Mapping[str, Any]) -> bool:
        return (result.get("evaluation_status") == "valid"
                and result.get("coverage_status") == "complete"
                and result.get("mode") == "full"
                and result.get("exact_robust_violation") is not None)

    def key(self, result: Mapping[str, Any]) -> tuple:
        if not self.eligible(result):
            raise ValueError("ExactFitnessComparator requires a valid complete Full result")
        if result.get("fitness_semantics_hash") != semantic_hashes()["fitness_semantics_hash"]:
            raise ValueError("fitness semantics mismatch")
        total = result["exact_robust_violation"]
        vector = result.get("exact_constraint_violation_vector")
        if not isinstance(vector, dict) or set(vector) != set(constraint_ids()):
            raise ValueError("incomplete exact violation vector")
        values = tuple(vector[name] for name in constraint_ids())
        if any(not isinstance(v, (int, float)) or not isfinite(v) or v < 0 for v in values):
            raise ValueError("invalid exact vector")
        if not isinstance(total, (int, float)) or not isfinite(total) or total != sum(values):
            raise ValueError("exact aggregate differs from vector")
        feasible = result.get("feasibility_status") == "feasible"
        if feasible != (total == 0):
            raise ValueError("contradictory feasible/exact result")
        if feasible:
            power = result.get("worst_corner_power_w")
            if power is None or not isfinite(power):
                raise ValueError("feasible result needs measured worst power")
            return (0, power)
        if result.get("feasibility_status") != "measured_infeasible":
            raise ValueError("invalid exact feasibility status")
        return (1, total, values)

    def compare(self, left: Mapping[str, Any], right: Mapping[str, Any]) -> int:
        a, b = self.key(left), self.key(right)
        return (a > b) - (a < b)


class PartialSearchComparator:
    """Search policy, not a physical ranking; never fills unknown metrics."""

    version = "partial_search_v1"

    def key(self, result: Mapping[str, Any]) -> tuple:
        if result.get("partial_feedback_hash") != semantic_hashes()["partial_feedback_hash"]:
            raise ValueError("partial search semantics mismatch")
        if result.get("evaluation_status") != "valid":
            return (2, inf, 0, 0, "")
        feedback = result["partial_feedback"]
        lower = feedback["violation_lower_bound"]
        if lower is not None and (not isfinite(lower) or lower < 0):
            raise ValueError("invalid observed lower bound")
        tier = 0 if result.get("feasibility_status") == "feasible" else 1
        return (tier, inf if lower is None else lower, -len(feedback["passed_corners"]),
                -feedback["passed_stages"], result["parameter_hash"])

    def compare(self, left: Mapping[str, Any], right: Mapping[str, Any]) -> int:
        a, b = self.key(left), self.key(right)
        return (a > b) - (a < b)


def compare_for_search(left: Mapping[str, Any], right: Mapping[str, Any]) -> int:
    """Pair dispatch only; NOT a transitive total order across mixed modes.

    Sorting mixed cohorts with this function is unsupported. The DE adapter
    binds mode; a wholly hierarchical cohort uses PartialSearchComparator.
    Full invalid/partial fallback also remains a heuristic, not exact truth.
    """
    exact = ExactFitnessComparator()
    if exact.eligible(left) and exact.eligible(right):
        return exact.compare(left, right)
    return PartialSearchComparator().compare(left, right)
