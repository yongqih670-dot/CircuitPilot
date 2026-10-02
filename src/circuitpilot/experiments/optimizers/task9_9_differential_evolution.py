"""Candidate-v3 DE with structured comparator selection; old DE stays frozen."""

from __future__ import annotations

from copy import deepcopy
from functools import cmp_to_key
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from circuitpilot.exceptions import ResearchExperimentError
from circuitpilot.experiments.optimizers.base import read_json_state, state_signature, write_json_state
from circuitpilot.experiments.optimizers.differential_evolution import DifferentialEvolutionOptimizer
from circuitpilot.task9_9_fitness import ExactFitnessComparator, PartialSearchComparator, compare_for_search
from circuitpilot.task9_9_spec import canonical_parameters, candidate_identity_hash, digest, semantic_hashes


class CandidateV3DifferentialEvolution(DifferentialEvolutionOptimizer):
    """Keep the frozen search-space/mutation algorithm; replace scalar selection.

    This separate adapter is deliberately not registered with the historical
    factory. It consumes evaluator results via tell_evaluation(), never an
    approximate scalar. One instance/checkpoint is bound to one feedback mode.
    The planned rand1bin path defaults to hierarchical and rejects Full input.
    Full-only pair dispatch is not a general mixed-feedback ordering solution.
    """

    STATE_SCHEMA_VERSION = "task9_9_structured_de_mode_bound_a1_v2"

    def __init__(self, config: Any, seed_context: Any, *, feedback_mode: str = "hierarchical") -> None:
        if feedback_mode not in ("full", "hierarchical"):
            raise ValueError("feedback_mode must be full or hierarchical")
        super().__init__(config, seed_context)
        self._feedback_mode = feedback_mode

    def _validate_mode(self, result: Mapping[str, Any]) -> None:
        if result.get("mode") != self._feedback_mode:
            raise ResearchExperimentError("DE feedback mode differs from bound mode; mixed feedback forbidden")

    def tell(self, *args: Any, **kwargs: Any) -> None:
        raise ResearchExperimentError("candidate-v3 DE requires tell_evaluation; scalar tell is disabled")

    def tell_evaluation(self, parameters: Mapping[str, float], result: Mapping[str, Any]) -> None:
        self._validate_mode(result)
        if self._pending is None or dict(parameters) != self._pending["candidate"]:
            raise ResearchExperimentError("evaluation does not match pending DE ask")
        if result.get("parameter_hash") != digest(canonical_parameters(parameters)):
            raise ResearchExperimentError("evaluator parameter hash differs from pending ask")
        if result.get("candidate_benchmark_hash") != candidate_identity_hash():
            raise ResearchExperimentError("DE feedback candidate implementation identity mismatch")
        for name in ("fitness_semantics_hash", "partial_feedback_hash"):
            if result.get(name) != semantic_hashes()[name]:
                raise ResearchExperimentError(f"DE feedback {name} mismatch")
        # Validate the structured result even during population initialization.
        compare_for_search(result, result)
        structured = deepcopy(dict(result))
        vector = list(self._pending["vector"])
        if self._pending["kind"] == "initialization":
            self._population.append(dict(parameters))
            self._vectors.append(vector)
            self._fitness.append(structured)
        else:
            index = int(self._pending["target_index"])
            if compare_for_search(structured, self._fitness[index]) < 0:
                self._population[index], self._vectors[index], self._fitness[index] = dict(parameters), vector, structured
            self._target_index += 1
            if self._target_index == self._population_size:
                self._generation += 1
                self._generation_vectors = self._generation_fitness = None
                self._target_index = 0
        self._history.append({"parameters": dict(parameters), "evaluation": structured})
        self._pending = None

    def _make_trial(self, target_index: int) -> np.ndarray:
        assert self._generation_vectors is not None and self._generation_fitness is not None
        vectors = np.asarray(self._generation_vectors, dtype=float)
        available = [i for i in range(self._population_size) if i != target_index]
        if self._strategy == "best1bin":
            comparator = ExactFitnessComparator() if all(ExactFitnessComparator.eligible(row) for row in self._generation_fitness) else PartialSearchComparator()
            base = min(range(self._population_size), key=cmp_to_key(
                lambda a, b: comparator.compare(self._generation_fitness[a], self._generation_fitness[b])))
            remaining = [i for i in available if i != base]
            first, second = self._rng.choice(remaining, size=2, replace=False)
            mutant = vectors[base] + self._mutation * (vectors[first] - vectors[second])
        else:
            first, second, third = self._rng.choice(available, size=3, replace=False)
            mutant = vectors[first] + self._mutation * (vectors[second] - vectors[third])
        mutant = np.clip(mutant, 0.0, 1.0)
        mask = self._rng.random(self._codec.dimension) < self._recombination
        mask[int(self._rng.integers(0, self._codec.dimension))] = True
        return np.where(mask, mutant, vectors[target_index])

    def get_best(self) -> dict[str, Any] | None:
        valid = [row for row in self._history if row["evaluation"]["evaluation_status"] == "valid"]
        comparator = ExactFitnessComparator() if all(ExactFitnessComparator.eligible(row["evaluation"]) for row in valid) else PartialSearchComparator()
        return deepcopy(min(valid, key=cmp_to_key(
            lambda a, b: comparator.compare(a["evaluation"], b["evaluation"])))) if valid else None

    def get_history(self) -> tuple[dict[str, Any], ...]:
        return tuple(deepcopy(self._history))

    def save_state(self, path: str | Path) -> Path:
        return write_json_state(path, {"schema_version": self.STATE_SCHEMA_VERSION,
            "feedback_mode": self._feedback_mode,
            "candidate_benchmark_hash": candidate_identity_hash(),
            "signature": state_signature(self._config), "semantic_hashes": semantic_hashes(),
            "rng_state": self._rng.bit_generator.state,
            **{name: getattr(self, "_" + name) for name in (
                "population", "vectors", "fitness", "generation", "target_index", "generation_vectors",
                "generation_fitness", "pending", "history")}})

    def load_state(self, path: str | Path) -> None:
        state = read_json_state(path)
        if (state.get("schema_version") != self.STATE_SCHEMA_VERSION
                or state.get("signature") != state_signature(self._config)
                or state.get("feedback_mode") != self._feedback_mode
                or state.get("candidate_benchmark_hash") != candidate_identity_hash()
                or state.get("semantic_hashes") != semantic_hashes()):
            raise ResearchExperimentError("candidate-v3 DE checkpoint identity mismatch")
        for row in state["fitness"]:
            self._validate_mode(row)
            compare_for_search(row, row)
        for row in state["history"]:
            self._validate_mode(row["evaluation"])
        for row in state.get("generation_fitness") or []:
            self._validate_mode(row)
        self._rng.bit_generator.state = state["rng_state"]
        for name in ("population", "vectors", "fitness", "generation", "target_index", "generation_vectors",
                     "generation_fitness", "pending", "history"):
            setattr(self, "_" + name, state[name])
