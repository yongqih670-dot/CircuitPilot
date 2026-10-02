"""18 fixed single-device/branch measurement controls, not the seven-role OTA interface."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

from circuitpilot.task9_protocol import CORNER_BY_ID
from circuitpilot.task9_9_calibration_protocol import ProtocolError
from circuitpilot.task9_9_evidence import read_table, electrical_lines
from circuitpilot.task9_9_spec import ROOT, load_requirements

VERSION = "task9_9_fixture_measurement_v1"
FIELDS = ("id", "vgs", "vds", "vth", "vdsat", "gm", "gds")
CORNERS = ("tt__nominal", "ss__low_v_high_t", "ff__high_v_low_t")
TEMPLATES = ROOT / "research/sky130/two_stage_ota/task9_7/revision_2"


def fixture_cases():
    result = []
    for polarity in ("nfet", "pfet"):
        for corner in CORNERS:
            for reverse in (False, True):
                result.append({"id": f"single_{polarity}_{corner}_{'reverse' if reverse else 'normal'}",
                               "kind": "single", "polarity": polarity, "corner_id": corner,
                               "reverse": reverse, "expected_event": "model_invalid" if reverse else "valid_pass",
                               "target_type": "negative_control" if reverse else "measurement_control"})
    for kind in ("splitter", "mirror"):
        for corner in CORNERS:
            result.append({"id": f"{kind}_{corner}", "kind": kind, "corner_id": corner,
                           "reverse": False, "expected_event": "valid_pass", "target_type": "measurement_control"})
    return result


def layout(case):
    if case["kind"] == "single":
        return ["d", "g", "s", "b", "vdd"], [], [("xm1", case["polarity"], ("d", "g", "s", "b"))]
    if case["kind"] == "splitter":
        return ["vdd", "d1", "d2", "g1", "g2", "gtail", "s1", "s2", "tail", "td"], ["vs1", "vs2", "vst"], [
            ("xm1", "nfet", ("d1", "g1", "s1", "0")), ("xm2", "nfet", ("d2", "g2", "s2", "0")),
            ("xmt", "nfet", ("td", "gtail", "0", "0"))]
    return ["vdd", "sref", "sout", "dref", "gref", "mirror", "gout", "dout_int", "dout"], [
        "vsref", "vsout", "vdrref", "vgref", "vgout", "vir", "vdr_out", "voutd"], [
        ("xmref", "pfet", ("dref", "gref", "sref", "vdd")),
        ("xmout", "pfet", ("dout_int", "gout", "sout", "vdd"))]


def vectors(case):
    nodes, sensors, devices = layout(case)
    nodecols = [f"v({n})" for n in nodes] + [f"i({s.upper()})" for s in sensors]
    devicecols = [f"@m.{name}.msky130_fd_pr__{polarity}_01v8[{f}]" for name, polarity, _ in devices for f in FIELDS]
    return nodecols, devicecols


def render_fixture(case, include_paths):
    corner = CORNER_BY_ID[case["corner_id"]]
    if case not in fixture_cases() or len(include_paths) != 3: raise ProtocolError("unregistered fixture")
    if any(re.search(r'[\s"\r\n]', p) for p in include_paths): raise ProtocolError("ASCII no-space model staging required")
    if case["kind"] == "single":
        source = corner.vdd_v if case["polarity"] == "pfet" else 0.
        sign = -1 if case["polarity"] == "pfet" else 1
        drain = source + sign * (-0.1 if case["reverse"] else 0.6)
        gate = source + sign * 0.9
        prefix = ("* Task9.9 fixed single-device fixture\n.option scale=1u reltol=1e-3 abstol=1e-12 vntol=1e-6\n"
                  ".param mc_mm_switch=0 mc_pr_switch=0\n" + "\n".join(f'.include "{p}"' for p in include_paths) +
                  f"\n.temp {corner.temperature_c:.17g}\nVDD vdd 0 DC {corner.vdd_v:.17g}\n"
                  f"VD d 0 DC {drain:.17g}\nVG g 0 DC {gate:.17g}\nVS s 0 DC {source:.17g}\nVB b 0 DC {source:.17g}\n"
                  f"XM1 d g s b sky130_fd_pr__{case['polarity']}_01v8 W=2 L=0.5\n")
        nc, dc = vectors(case)
        return prefix + ".control\nset wr_singlescale\nset wr_vecnames\nset numdgt=17\nop\n" + \
            f"wrdata fixture_nodes.dat {' '.join(nc)}\nwrdata fixture_devices.dat {' '.join(dc)}\nquit\n.endc\n.end\n"
    path = TEMPLATES / ("recovery/branch_current_splitter_gtail.cir.in" if case["kind"] == "splitter" else "branch_diode_mirror.cir.in")
    text = path.read_text(encoding="utf-8")
    values = dict(zip(("__INVARIANT_PATH__", "__NFET_CORNER_PATH__", "__PFET_CORNER_PATH__"), include_paths))
    values.update({"__TEMP_C__": f"{corner.temperature_c:.17g}", "__VDD_V__": f"{corner.vdd_v:.17g}",
                   "__VDD_MINUS_0P8_V__": f"{corner.vdd_v - .8:.17g}",
                   "__OP_OUTPUT_PATH__": "fixture_nodes.dat", "__DEVICE_OUTPUT_PATH__": "fixture_devices.dat"})
    for old, value in values.items(): text = text.replace(old, value)
    result = text.replace("set wr_vecnames\n", "set wr_vecnames\nset numdgt=17\n")
    if electrical_lines(text) != electrical_lines(result): raise ProtocolError("branch electrical change")
    return result


def check_connections(case, netlist, include_paths):
    # Exact electrical equality to the deterministic registered wiring, not just node names.
    expected = render_fixture(case, include_paths)
    if electrical_lines(netlist) != electrical_lines(expected) or netlist != expected:
        raise ProtocolError("fixture wiring / excitation / export differs from registered case")
    return True


def check_fixture_values(case, node_values, device_values):
    spec = load_requirements()
    tol = spec["evaluation_validity_conditions"]["coordinate_tolerance_v"]
    nodes, sensors, devices = layout(case)
    from circuitpilot.task9_9_model_validity import finite
    values = [finite(v, "fixture") for v in node_values + device_values]
    if len(node_values) != len(nodes) + len(sensors) or len(device_values) != len(devices) * len(FIELDS):
        raise ProtocolError("fixture-specific cardinality")
    ports = dict(zip(nodes, values)); ports["0"] = 0.
    currents = dict(zip(sensors, values[len(nodes):len(nodes)+len(sensors)]))
    corner = CORNER_BY_ID[case["corner_id"]]
    if abs(ports["vdd"] - corner.vdd_v) > 1e-9: raise ProtocolError("fixture VDD mismatch")
    relations = []
    if case["kind"] == "single":
        source = corner.vdd_v if case["polarity"] == "pfet" else 0
        sign = -1 if case["polarity"] == "pfet" else 1
        expected = {"s": source, "b": source, "g": source + sign * .9,
                    "d": source + sign * (-.1 if case["reverse"] else .6)}
        if any(abs(ports[n]-v) > tol for n, v in expected.items()): raise ProtocolError("fixture excitation mismatch")
    if case["kind"] == "splitter":
        expected = {"d1": .8, "d2": .8, "g1": .9, "g2": .9, "gtail": .9}
        if any(abs(ports[n]-v) > tol for n,v in expected.items()) or any(
                abs(ports[a]-ports[b]) > tol for a,b in (("s1", "tail"), ("s2", "tail"), ("tail", "td"))):
            raise ProtocolError("splitter source/sensor voltage mismatch")
        relations = [[-currents["vs1"], -currents["vs2"], currents["vst"]]]
    if case["kind"] == "mirror":
        relations = [[-currents["vdrref"], currents["vgref"], currents["vgout"], currents["vir"]],
                     [-currents["vdr_out"], currents["voutd"]], [currents["vir"], -1e-5]]
        if abs(ports["dref"]-ports["gref"]) > tol: raise ProtocolError("diode reference has unequal VGS/VDS")
        if any(abs(ports[a]-ports[b]) > tol for a,b in (("sref", "vdd"), ("sout", "vdd"),
                ("dref", "mirror"), ("mirror", "gref"), ("mirror", "gout"), ("dout_int", "dout"))) or abs(ports["dout"]-(corner.vdd_v-.8)) > tol:
            raise ProtocolError("mirror clamp/sensor voltage mismatch")
    kcl = [{"residual_a": sum(row), "tolerance_a": len(row)*1e-12 + 1e-3*sum(abs(v) for v in row)} for row in relations]
    if any(abs(row["residual_a"]) > row["tolerance_a"] for row in kcl): raise ProtocolError("sensor KCL mismatch")
    domain_valid = True; diagnostics = []
    for index, (name, polarity, terminals) in enumerate(devices):
        d, g, s, b = (ports[n] for n in terminals)
        signed = {"vgs": g-s, "vds": d-s, "vbs": b-s}
        model = dict(zip(FIELDS, device_values[index*len(FIELDS):(index+1)*len(FIELDS)]))
        limits = spec["model_validity_conditions"][polarity]
        valid = all(low <= signed[axis] <= high for axis, (low, high) in limits.items())
        domain_valid &= valid
        sign = -1 if polarity == "pfet" else 1
        # Deliberate reverse controls are outside the forward model domain. Internal
        # swapped-source BSIM coordinates are retained, not treated as forward data.
        if not case["reverse"] and any(abs(model[axis] - sign*signed[axis]) > tol for axis in ("vgs", "vds")):
            raise ProtocolError("fixture model coordinate mismatch")
        if not case["reverse"] and polarity == "pfet" and (model["vgs"] < 0 or model["vth"] < 0):
            raise ProtocolError("PFET normalized coordinates must match frozen semantics")
        diagnostics.append({"device": name, "signed_voltage_v": signed, "model": model, "model_valid": valid,
                            "internal_coordinate_check": "not_applicable_reverse_control" if case["reverse"] else "pass",
                            "saturation_margin_v": model["vds"]-model["vdsat"],
                            "vgs_minus_vth_v": model["vgs"]-model["vth"],
                            "gm_over_abs_id": model["gm"]/abs(model["id"]) if abs(model["id"]) > 1e-11 else None})
    return {"event": "valid_pass" if domain_valid else "model_invalid", "kcl": kcl,
            "diagnostics": diagnostics, "internal_id_is_sensor_current": False,
            "physical_ota_constraints": None}


def parse_fixture(case, directory: Path, *, expected_hashes: dict, returncode: int):
    files = ("circuit.cir", "ngspice.log", "fixture_nodes.dat", "fixture_devices.dat")
    raw = {name: (directory/name).read_bytes() if (directory/name).is_file() else b"" for name in files}
    issues = [name for name, content in raw.items() if not content]
    if returncode != 0 or re.search(load_requirements()["simulation_error_conditions"]["log_error_regex"],
                                   raw["ngspice.log"].decode("utf-8", errors="replace")):
        return {"event": "simulation_error", "evidence_issues": issues}
    if issues: return {"event": "missing_evidence", "evidence_issues": issues}
    if any(expected_hashes.get(name) != sha256(raw[name]).hexdigest() for name in files):
        return {"event": "integrity_error"}
    nc, dc = vectors(case)
    nr, dr = read_table(directory / "fixture_nodes.dat", nc), read_table(directory / "fixture_devices.dat", dc)
    if len(nr) != 1 or len(dr) != 1: raise ProtocolError("OP control must export one row")
    return check_fixture_values(case, nr[0][1:], dr[0][1:])
