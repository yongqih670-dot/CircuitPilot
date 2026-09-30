"""Static-only Task 9.7 revision-2 protocol checker. Never launches ngspice."""

from __future__ import annotations

import json
import math
import re
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/sky130/two_stage_ota/task9_7"
REV = BASE / "revision_2"
PHASE_A_SHA256 = "671eab40f935e7711554d364403c74d46fc4bb147d09594b149a72eef761dcd9"
TOKEN = re.compile(r"__[A-Z0-9_]+__")
SAFE_PATH = re.compile(r"[A-Za-z0-9_./:\\-]+")
QUANTITIES = ("id", "vgs", "vds", "vth", "vdsat", "gm", "gds")


def render(template: str, *, vdd_v: float, temperature_c: float,
           invariant_path: str, nfet_corner_path: str, pfet_corner_path: str,
           op_output_path: str, device_output_path: str) -> str:
    if not all(math.isfinite(x) for x in (vdd_v, temperature_c)) or not 0.8 < vdd_v <= 2.0:
        raise ValueError("VDD/temperature must be finite; VDD must exceed 0.8 V and stay <=2.0 V")
    paths = (invariant_path, nfet_corner_path, pfet_corner_path,
             op_output_path, device_output_path)
    if any(not SAFE_PATH.fullmatch(p) or TOKEN.search(p) for p in paths):
        raise ValueError("model/output paths must be nonempty ASCII-safe paths")
    replacements = {
        "__INVARIANT_PATH__": invariant_path,
        "__NFET_CORNER_PATH__": nfet_corner_path,
        "__PFET_CORNER_PATH__": pfet_corner_path,
        "__OP_OUTPUT_PATH__": op_output_path,
        "__DEVICE_OUTPUT_PATH__": device_output_path,
        "__TEMP_C__": f"{temperature_c:.12g}",
        "__VDD_V__": f"{vdd_v:.12g}",
        "__VDD_MINUS_0P8_V__": f"{vdd_v - 0.8:.12g}",
    }
    for key, value in replacements.items():
        template = template.replace(key, value)
    if TOKEN.search(template):
        raise ValueError("unresolved netlist token")
    return template


def elements(netlist: str) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for raw in netlist.splitlines():
        line = raw.strip()
        if not line or line.startswith(("*", ".", "+")):
            continue
        fields = tuple(line.split())
        if fields[0].lower() in ("set", "op", "wrdata", "quit"):
            continue
        if fields[0][0].isalpha():
            key = fields[0].upper()
            if key in found:
                raise ValueError(f"duplicate element: {key}")
            found[key] = fields
    return found


EXPECTED = {
    "splitter": {
        "X": {
            "XM1": ("d1", "g1", "s1", "0", "sky130_fd_pr__nfet_01v8"),
            "XM2": ("d2", "g2", "s2", "0", "sky130_fd_pr__nfet_01v8"),
            "XMT": ("td", "gt", "0", "0", "sky130_fd_pr__nfet_01v8"),
        },
        "VI": {
            "VDD": ("vdd", "0", "1.8"),
            "VCLAMP1": ("vdd", "d1", "1"),
            "VCLAMP2": ("vdd", "d2", "1"),
            "VG1": ("g1", "0", "0.9"),
            "VG2": ("g2", "0", "0.9"),
            "VGT": ("gt", "0", "0.9"),
            "VS1": ("s1", "tail", "0"),
            "VS2": ("s2", "tail", "0"),
            "VST": ("tail", "td", "0"),
        },
        "kcl": {"tail": {"VS1": -1, "VS2": -1, "VST": 1}},
    },
    "mirror": {
        "X": {
            "XMREF": ("dref", "gref", "sref", "vdd", "sky130_fd_pr__pfet_01v8"),
            "XMOUT": ("dout_int", "gout", "sout", "vdd", "sky130_fd_pr__pfet_01v8"),
        },
        "VI": {
            "VDD": ("vdd", "0", "1.8"),
            "VSREF": ("vdd", "sref", "0"),
            "VSOUT": ("vdd", "sout", "0"),
            "VDRREF": ("dref", "mirror", "0"),
            "VGREF": ("mirror", "gref", "0"),
            "VGOUT": ("mirror", "gout", "0"),
            "VIR": ("mirror", "iref_top", "0"),
            "IREF": ("iref_top", "0", "10u"),
            "VDR_OUT": ("dout_int", "dout", "0"),
            "VOUTD": ("dout", "0", "1"),
        },
        "kcl": {
            "mirror": {"VDRREF": -1, "VGREF": 1, "VGOUT": 1, "VIR": 1},
            "dout": {"VDR_OUT": -1, "VOUTD": 1},
        },
    },
}


def _voltage_value(value: str) -> float:
    return float(value)


def check_netlist(kind: str, netlist: str, *, vdd_v: float = 1.8,
                  temperature_c: float | None = None,
                  expected_includes: tuple[str, str, str] | None = None) -> dict[str, dict[str, int]]:
    """Reject missing/extra components, wrong ports, polarity, or voltage contradictions."""
    if kind not in EXPECTED or TOKEN.search(netlist):
        raise ValueError("unknown branch kind or unresolved tokens")
    lines = [line.strip() for line in netlist.splitlines()]
    directives = [line for line in lines if line.startswith(".")]
    if (directives.count(".option scale=1u reltol=1e-3 abstol=1e-12 vntol=1e-6") != 1
            or directives.count(".param mc_mm_switch=0 mc_pr_switch=0") != 1
            or any(not line.startswith((".option ", ".param ", ".include \"", ".temp "))
                   and line not in (".control", ".endc", ".end") for line in directives)):
        raise ValueError("unexpected netlist option/parameter/analysis directive")
    if (lines.count(".control") != 1 or lines.count("op") != 1
            or lines.count(".endc") != 1 or lines.count(".end") != 1
            or len([line for line in lines if line.startswith("wrdata ")]) != 2):
        raise ValueError("expected one OP and two complete data exports")
    includes = tuple(line.removeprefix('.include "').removesuffix('"')
                     for line in lines if line.startswith('.include "'))
    if len(includes) != 3 or (expected_includes is not None and includes != expected_includes):
        raise ValueError("missing or wrong model include ordering")
    temperatures = [line for line in lines if line.startswith(".temp ")]
    if len(temperatures) != 1 or len(temperatures[0].split()) != 2 or (temperature_c is not None and
                                  not math.isclose(float(temperatures[0].split()[1]),
                                                   temperature_c, abs_tol=1e-12)):
        raise ValueError("wrong or missing temperature")
    spec = EXPECTED[kind]
    got = elements(netlist)
    if set(got) != set(spec["X"]) | set(spec["VI"]):
        raise ValueError("branch components differ from preregistered connectivity")
    for name, ports in spec["X"].items():
        fields = got[name]
        if len(fields) != 8 or tuple(fields[1:6]) != ports or fields[6:] != ("W=7", "L=0.6"):
            raise ValueError(f"unexpected D/G/S/B/model/geometry: {name}")
    for name, (plus, minus, value) in spec["VI"].items():
        fields = got[name]
        if len(fields) != 5 or fields[1:4] != (plus, minus, "DC"):
            raise ValueError(f"unexpected sensor/excitation connection: {name}")
        if name == "IREF":
            if fields[4].lower() != value:
                raise ValueError("IREF is fixed at 10 uA")
        elif not math.isclose(_voltage_value(fields[4]),
                              vdd_v if name == "VDD" else vdd_v - 0.8
                              if name in ("VCLAMP1", "VCLAMP2", "VOUTD") else float(value),
                              abs_tol=1e-12):
            raise ValueError(f"unexpected bias: {name}")
    for name in spec["X"]:
        model = spec["X"][name][4]
        internal = f"m.{name.lower()}.m{model}"
        for quantity in QUANTITIES:
            if f"@{internal}[{quantity}]" not in netlist:
                raise ValueError(f"missing internal vector {name}/{quantity}")
    for node, signs in spec["kcl"].items():
        for name, sign in signs.items():
            fields = got[name]
            actual = (1 if fields[1] == node else 0) - (1 if fields[2] == node else 0)
            if actual != sign or f"i({name})" not in netlist:
                raise ValueError(f"wrong KCL sensor polarity/measurement at {node}/{name}")
    # The PFET reference drain and gate are connected only via zero-volt meters.
    if kind == "mirror":
        assert got["VDRREF"][1:3] == ("dref", "mirror")
        assert got["VGREF"][1:3] == ("mirror", "gref")
        if any(float(got[name][4]) != 0 for name in ("VDRREF", "VGREF")):
            raise ValueError("diode connection was overconstrained")
    # All DC nodes must have a conductive topology path to ground; the voltage
    # source subgraph must not contain mutually contradictory imposed voltages.
    graph: dict[str, list[tuple[str, float | None]]] = {}
    for fields in got.values():
        if fields[0][0] in ("V", "I"):
            a, b = fields[1:3]
            voltage = float(fields[4]) if fields[0][0] == "V" else None
        else:
            a, b, c, d = fields[1:5]
            # Only the D-S path is a possible DC path; a gate or bulk is not
            # silently treated as a conducting terminal.
            for left, right in ((a, c),):
                graph.setdefault(left, []).append((right, None))
                graph.setdefault(right, []).append((left, None))
            continue
        graph.setdefault(a, []).append((b, voltage))
        graph.setdefault(b, []).append((a, -voltage if voltage is not None else None))
    reached, pending = set(), ["0"]
    while pending:
        node = pending.pop()
        if node not in reached:
            reached.add(node)
            pending.extend(other for other, _ in graph.get(node, []))
    if set(graph) != reached:
        raise ValueError("structurally floating DC node")
    fixed: dict[str, float] = {}
    for start in graph:
        if start in fixed:
            continue
        fixed[start] = 0.0
        pending = [start]
        while pending:
            node = pending.pop()
            for other, voltage in graph[node]:
                if voltage is None:
                    continue
                predicted = fixed[node] - voltage
                if other in fixed:
                    if not math.isclose(fixed[other], predicted, abs_tol=1e-9):
                        raise ValueError("contradictory voltage-source constraints")
                else:
                    fixed[other] = predicted
                    pending.append(other)
    return spec["kcl"]


def kcl_tolerance(currents: list[float], *, reltol: float = 1e-3,
                  abstol_a: float = 1e-12) -> float:
    if not currents or not all(math.isfinite(x) for x in currents):
        raise ValueError("KCL needs finite current measurements")
    return len(currents) * abstol_a + reltol * sum(abs(x) for x in currents)


def locate_boundary(observe, *, maximum_midpoints: int = 5,
                    target_v: float = 0.05, monotonic_tolerance_v: float = 1e-5):
    """Deterministic calibration-only bisection; returns records or a failure reason."""
    records = []
    def sample(gate):
        try:
            f = float(observe(gate))
        except (TypeError, ValueError, OverflowError):
            f = None
        if f is not None and not math.isfinite(f):
            f = None
        records.append((gate, f))
        return f
    lo, hi = 0.0, 1.2
    flo = sample(lo)
    if flo is None:
        return records, "nonfinite_or_missing"
    fhi = sample(hi)
    if fhi is None:
        return records, "nonfinite_or_missing"
    if flo > fhi + monotonic_tolerance_v:
        return records, "nonmonotone_endpoints"
    if abs(flo) <= target_v or abs(fhi) <= target_v:
        return records, "covered"
    if not flo < 0 < fhi:
        return records, "unbracketed"
    for _ in range(maximum_midpoints):
        mid = (lo + hi) / 2
        fm = sample(mid)
        if fm is None:
            return records, "nonfinite_or_missing"
        if fm < flo - monotonic_tolerance_v or fm > fhi + monotonic_tolerance_v:
            return records, "nonmonotone_interval"
        if abs(fm) <= target_v:
            return records, "covered"
        if fm < 0:
            lo, flo = mid, fm
        else:
            hi, fhi = mid, fm
    return records, "not_covered_within_budget"


def check_plan() -> None:
    assert sha256((BASE / "execution_plan.json").read_bytes()).hexdigest() == PHASE_A_SHA256
    plan = json.loads((REV / "execution_plan_revision_2.json").read_text(encoding="utf-8"))
    assert plan["phase_b_approved"] is False and plan["simulation_allowed_now"] is False
    assert plan["benchmark_v3_adopted"] is False and plan["task10_gate_open"] is False
    assert plan["parent_phase_a_plan_sha256"] == PHASE_A_SHA256
    allocations = plan["activity_process_allocations"]
    assert sum(allocations.values()) == plan["allocated_maximum_ngspice_processes"] == 1010
    assert plan["global_limits"]["maximum_ngspice_processes"] == 1100
    assert plan["unallocated_global_process_slack_not_spendable_without_new_approval"] == 90
    assert plan["calibration"]["maximum_process_count"] == 60 * 11 == 660
    assert plan["known_diagnostic_cases"]["fresh_best_design_device_op"]["device_count"] == 7


def main() -> None:
    check_plan()
    plan = json.loads((REV / "execution_plan_revision_2.json").read_text(encoding="utf-8"))
    checked = 0
    for corner in plan["process_corners"]:
        for condition in plan["conditions"]:
            args = dict(vdd_v=condition["vdd_v"], temperature_c=condition["temperature_c"],
                        invariant_path="models/invariant.spice",
                        nfet_corner_path=f"models/nfet_{corner}.spice",
                        pfet_corner_path=f"models/pfet_{corner}.spice",
                        op_output_path="out/op.dat", device_output_path="out/devices.dat")
            for kind, file in (("splitter", "branch_current_splitter.cir.in"),
                               ("mirror", "branch_diode_mirror.cir.in")):
                check_netlist(kind, render((REV / file).read_text(encoding="utf-8"), **args),
                              vdd_v=condition["vdd_v"],
                              temperature_c=condition["temperature_c"],
                              expected_includes=(args["invariant_path"], args["nfet_corner_path"],
                                                 args["pfet_corner_path"]))
                checked += 1
    print(f"PASS {checked} rendered probe cases: components, D/G/S/B, excitation, "
          "sensor incidence, no structural float or voltage contradiction")
    print("PASS plan: frozen parent hash, authorization gates and budget arithmetic")
    print("NO SIMULATION STARTED")


if __name__ == "__main__":
    main()
