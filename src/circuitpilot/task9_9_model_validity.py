"""Signed SKY130 voltage domains and recorded-sample trace checks, v1."""

from __future__ import annotations

from math import isfinite
from typing import Any, Mapping

from circuitpilot.sky130_two_stage_ota import DEVICE_ROLE_MAPPING, DEVICE_ROLES, PFET_ROLES
from circuitpilot.task9_9_spec import load_requirements


class EvidenceProblem(ValueError):
    def __init__(self, status: str, rule: str, message: str):
        super().__init__(message)
        self.status, self.rule = status, rule


def finite(value: Any, name: str) -> float:
    if value is None:
        raise EvidenceProblem("missing_evidence", "required_physical_fields_present", f"missing {name}")
    if isinstance(value, bool):
        raise EvidenceProblem("measurement_invalid", "required_physical_fields_present", f"boolean {name}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise EvidenceProblem("measurement_invalid", "required_physical_fields_present", f"nonnumeric {name}") from exc
    if not isfinite(number):
        raise EvidenceProblem("measurement_invalid", "required_physical_fields_present", f"nonfinite {name}")
    return number


def terminal_coordinates(role: str, nodes: Mapping[str, float]) -> dict[str, Any]:
    d, g, s, b = DEVICE_ROLE_MAPPING[role]["nodes"]
    available = {"gnd": 0.0, **nodes}
    terminals = {port: finite(available.get(node), f"{role}.{node}")
                 for port, node in zip(("vd", "vg", "vs", "vb"), (d, g, s, b))}
    vd, vg, vs, vb = (terminals[x] for x in ("vd", "vg", "vs", "vb"))
    signed = {"vgs": vg - vs, "vds": vd - vs, "vbs": vb - vs}
    orientation = -1 if role in PFET_ROLES else 1
    return {"terminals_v": terminals, "signed_v": signed,
            "device_oriented_v": {key: orientation * value for key, value in signed.items()}}


def range_summary(role: str, samples: list[Mapping[str, float]], times: list[float]) -> dict[str, Any]:
    spec = load_requirements()["model_validity_conditions"]
    limits = spec["pfet" if role in PFET_ROLES else "nfet"]
    coordinates = [terminal_coordinates(role, nodes) for nodes in samples]
    summary = {}
    union = set()
    for axis, (low, high) in limits.items():
        values = [row["signed_v"][axis] for row in coordinates]
        excursions = [max(0.0, low - value, value - high) for value in values]
        violations = [i for i, value in enumerate(excursions) if value > 0]
        union.update(violations)
        summary[axis] = {"min_v": min(values), "max_v": max(values),
            "bound_v": [low, high], "violation_sample_count": len(violations),
            "first_observed_violation_time_s": times[violations[0]] if violations else None,
            "maximum_observed_excursion_v": max(excursions)}
    return {"role": role, "coordinates": coordinates[0] if len(samples) == 1 else None,
            "axes": summary, "violation_sample_count": len(union),
            "first_observed_violation_time_s": times[min(union)] if union else None,
            "model_range_valid": not union}


def bias_evidence(nodes: Mapping[str, float], devices: Mapping[str, Mapping[str, float]]) -> dict[str, Any]:
    spec = load_requirements()
    result = {}
    for name in spec["evaluation_validity_conditions"]["required_node_fields"]:
        finite(nodes.get(name), name)
    for role in DEVICE_ROLES:
        model = {name: finite(devices.get(role, {}).get(name), f"{role}.{name}")
                 for name in spec["evaluation_validity_conditions"]["required_model_fields"]}
        coordinates = terminal_coordinates(role, nodes)
        oriented = coordinates["device_oriented_v"]
        tol = spec["evaluation_validity_conditions"]["coordinate_tolerance_v"]
        if (abs(oriented["vgs"] - model["vgs"]) > tol
                or abs(oriented["vds"] - model["vds"]) > tol
                or (role in PFET_ROLES and (model["vgs"] < 0 or model["vth"] < 0))):
            raise EvidenceProblem("measurement_invalid", "model_coordinates_consistent", f"coordinate mismatch: {role}")
        current = model["id"]
        result[role] = {"range": range_summary(role, [nodes], [0.0]),
            "model": model, "coordinates": coordinates,
            "diagnostics": {"vgs_minus_vth": model["vgs"] - model["vth"],
                "vgs_gt_vth": model["vgs"] > model["vth"],
                "saturation_margin_v": model["vds"] - model["vdsat"],
                "gm_over_abs_id": model["gm"] / abs(current) if abs(current) > spec["diagnostic_metrics"]["gm_id_numerical_floor_a"] else None}}
    return result


def transient_range_evidence(trace: Mapping[str, Any]) -> dict[str, Any]:
    spec = load_requirements()
    config = spec["configuration"]
    if not trace or not trace.get("time_s") or not trace.get("nodes"):
        raise EvidenceProblem("missing_evidence", "transient_model_range_trace_available", "terminal trace absent")
    if trace.get("grid") != config["transient_grid"]:
        raise EvidenceProblem("measurement_invalid", "transient_complete", "unapproved output grid")
    times = [finite(t, "time_s") for t in trace["time_s"]]
    if len(times) < 2 or len(times) != len(trace["nodes"]) or any(b <= a for a, b in zip(times, times[1:])):
        raise EvidenceProblem("measurement_invalid", "transient_complete", "invalid or unsynchronized trace")
    tol = config["transient_time_tolerance_s"]
    if abs(times[0]) > tol or abs(times[-1] - config["transient_stop_s"]) > tol:
        raise EvidenceProblem("measurement_invalid", "transient_complete", "trace does not cover entire frozen interval")
    if max(b - a for a, b in zip(times, times[1:])) > config["transient_max_step_s"] + tol:
        raise EvidenceProblem("measurement_invalid", "transient_complete", "saved sample gaps exceed frozen max step")
    summaries = {role: range_summary(role, trace["nodes"], times) for role in DEVICE_ROLES}
    return {"devices": summaries, "sample_count": len(times), "interval_s": [times[0], times[-1]],
            "grid": trace["grid"], "all_model_ranges_valid": all(row["model_range_valid"] for row in summaries.values()),
            "statement": "No violation was observed at the recorded transient samples." if all(row["model_range_valid"] for row in summaries.values()) else "Model-range violations were observed at recorded transient samples."}
