"""Preregistered post-freeze sampler. No actual calibration/holdout is generated here."""
from __future__ import annotations

from circuitpilot.task7_protocol import SEARCH_DIMENSIONS, decode_unit_candidate
from circuitpilot.task9_9_calibration_protocol import ProtocolError
from circuitpilot.task9_9_spec import canonical_parameters, digest

VERSION = "task9_9_independent_sobol_sampling_v1"
PARTITIONS = {"fresh_calibration": (9909001, 3), "sealed_holdout": (9909002, 2)}


def generate_partition(partition, *, approval, final_benchmark_hash, forbidden_parameters,
                       sampler_factory=None):
    """Call only after final freeze and separately approved generation. No result-driven redraw.

    A duplicate or unit-space derived neighbour (<=0.02 L-infinity) fails the whole
    generation transaction; output is quarantined, never filled by a new seed.
    forbidden_parameters must include historical/development + the other partition.
    """
    if (partition not in PARTITIONS or approval.get("status") != "approved"
            or approval.get("generation_authorized") is not True
            or approval.get("final_benchmark_hash") != final_benchmark_hash
            or approval.get("protocol_version") != VERSION
            or not isinstance(final_benchmark_hash, str) or len(final_benchmark_hash) != 64
            or not approval.get("freeze_record_hash")
            or approval.get("forbidden_registry_complete") is not True):
        raise ProtocolError("generation requires final freeze, complete exclusion registry and explicit approval")
    from math import log10
    def unit(params):
        params = canonical_parameters(params)
        return [(log10(params[name]) - log10(low)) / (log10(high) - log10(low)) if logarithmic
                else (params[name] - low) / (high - low) for name, low, high, logarithmic in SEARCH_DIMENSIONS]
    if sampler_factory is None:
        from scipy.stats import qmc
        sampler_factory = qmc.Sobol
    seed, exponent = PARTITIONS[partition]
    coordinates = sampler_factory(d=len(SEARCH_DIMENSIONS), scramble=True, seed=seed).random_base2(exponent)
    if len(coordinates) != 2 ** exponent: raise ProtocolError("wrong Sobol cardinality")
    seen = [unit(p) for p in forbidden_parameters]
    rows = []
    for index, vector in enumerate(coordinates):
        params = canonical_parameters(decode_unit_candidate(vector))
        values = unit(params)
        if any(max(abs(a-b) for a, b in zip(values, prior)) <= 0.02 for prior in seen):
            raise ProtocolError("duplicate/derived sample; stop without redraw")
        seen.append(values)
        rows.append({"sample_id": f"{partition}_{index:02d}", "parameters": params,
                     "parameters_hash": digest(params), "generator_seed": seed,
                     "data_tier": "future_validation", "partition": partition, "development_sample": False,
                     "final_benchmark_hash": final_benchmark_hash, "generated_after_freeze": True,
                     "generation_protocol_version": VERSION, "parent_sample_id": None})
    return rows
