"""Explicitly synthetic evidence: it can never be an independent witness."""

from hashlib import sha256

from circuitpilot.sky130_two_stage_ota import DEVICE_ROLES, PFET_ROLES
from circuitpilot.task7_protocol import SEARCH_DIMENSIONS
from circuitpilot.task9_protocol import CANONICAL_CORNER_ORDER, CORNER_BY_ID
from circuitpilot.task9_9_evidence import seal_stage
from circuitpilot.task9_9_model_validity import terminal_coordinates
from circuitpilot.task9_9_spec import digest, expected_identity, load_requirements


def parameters():
    return {name: (low + high) / 2 for name, low, high, _ in SEARCH_DIMENSIONS}


def stage(kind="op", corner_id="tt__nominal", params=None):
    spec = load_requirements()
    corner = CORNER_BY_ID[corner_id]
    run_id = f"synthetic_{corner_id}_{kind}"
    nodes = {"vdd": corner.vdd_v, "vin_plus": .9, "vin_minus": .9,
             "mirror": .75, "stage1_out": .8, "tail": .15,
             "tail_bias": .72, "second_load_bias": .6, "vout": 1.0}
    devices = {}
    for role in DEVICE_ROLES:
        oriented = terminal_coordinates(role, nodes)["device_oriented_v"]
        devices[role] = {"vgs": oriented["vgs"], "vds": oriented["vds"],
            "vth": oriented["vgs"] + .01, "vdsat": .05,
            "gm": 1e-5, "gds": 1e-7, "id": -1e-6 if role in PFET_ROLES else 1e-6}
    metrics = {"op": {"dc_power_w": .0002, "output_dc_voltage": 1.0},
               "ac": {"dc_gain_db": 40., "ugf_hz": 1e6, "phase_margin_deg": 60.},
               "transient": {"positive_slew_v_per_s": 1e6, "negative_slew_v_per_s": 1e6}}[kind]
    statuses = {"ugf_status": "measured", "phase_margin_status": "measured",
                "positive_slew_status": "measured", "negative_slew_status": "measured"}
    result = {"stage": kind, "corner_id": corner_id, "process_corner": corner.process_corner,
        "parameter_hash": digest(params or parameters()), "identity": expected_identity(),
        "run_id": run_id, "process_status": "success", "returncode": 0,
        "process_calls": 1, "process_seconds": .25, "metrics": metrics,
        "statuses": statuses, "nodes": nodes, "devices": devices, "trace": {},
        "applied_vdd_v": corner.vdd_v, "reported_temperature_c": corner.temperature_c, "artifacts": {}}
    if kind == "transient":
        result["trace"] = {"grid": spec["configuration"]["transient_grid"],
            "time_s": [i * 2e-9 for i in range(2001)], "nodes": [dict(nodes) for _ in range(2001)]}
    for name in spec["evaluation_validity_conditions"]["required_artifact_roles"][kind]:
        content = "synthetic test evidence only" if name != "log" else f"Doing analysis at TEMP = {corner.temperature_c}\n"
        result["artifacts"][name] = {"content": content, "sha256": sha256(content.encode()).hexdigest(), "run_id": run_id}
    return seal_stage(result)


def bundle(full=False, mode="full"):
    corners = CANONICAL_CORNER_ORDER if full else ("tt__nominal",)
    return {"identity": expected_identity(), "parameters": parameters(), "mode": mode,
        "data_tier": "synthetic", "source_kind": "synthetic", "termination_reason": "finished" if full else "early_stop",
        "corners": [{"corner_id": corner, "stages": {kind: stage(kind, corner) for kind in
                    (("op", "ac", "transient") if full else ("op",))}} for corner in corners]}
