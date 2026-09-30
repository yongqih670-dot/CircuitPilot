"""No-simulation regression checks for the separately approvable revision 2."""

from pathlib import Path
from hashlib import sha256
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from task9_7_revision_2_check import (  # noqa: E402
    REV, check_netlist, check_plan, kcl_tolerance, locate_boundary, render,
)


ARGS = dict(vdd_v=1.8, temperature_c=27, invariant_path="models/invariant.spice",
            nfet_corner_path="models/nfet_tt.spice", pfet_corner_path="models/pfet_tt.spice",
            op_output_path="out/op.dat", device_output_path="out/devices.dat")


def rendered(kind: str) -> str:
    filename = "branch_current_splitter.cir.in" if kind == "splitter" else "branch_diode_mirror.cir.in"
    return render((REV / filename).read_text(encoding="utf-8"), **ARGS)


def test_parent_plan_and_revision_budget_stay_closed() -> None:
    check_plan()
    assert sha256((REV / "execution_plan_revision_2.json").read_bytes()).hexdigest() == (
        "16f800e9a910078418ccbf0012a6837e3bb606110b6d13abad7dbf2c12a1ba22")


@pytest.mark.parametrize("kind", ["splitter", "mirror"])
def test_static_connections_and_vectors(kind: str) -> None:
    assert check_netlist(kind, rendered(kind))


def test_splitter_reversed_sensor_rejected() -> None:
    with pytest.raises(ValueError, match="connection"):
        check_netlist("splitter", rendered("splitter").replace("VS1 s1 tail DC 0", "VS1 tail s1 DC 0"))


def test_mirror_extra_diode_gate_bias_rejected() -> None:
    with pytest.raises(ValueError, match="components"):
        check_netlist("mirror", rendered("mirror").replace(".control", "VBAD gref 0 DC 0.9\n.control"))


def test_mirror_nonzero_diode_meter_rejected() -> None:
    with pytest.raises(ValueError, match="bias"):
        check_netlist("mirror", rendered("mirror").replace("VGREF mirror gref DC 0", "VGREF mirror gref DC 0.1"))


def test_missing_internal_vector_rejected() -> None:
    with pytest.raises(ValueError, match="internal vector"):
        check_netlist("splitter", rendered("splitter").replace("@m.xm1.msky130_fd_pr__nfet_01v8[id]", "0"))


def test_wrong_temperature_and_include_rejected() -> None:
    with pytest.raises(ValueError, match="temperature"):
        check_netlist("mirror", rendered("mirror").replace(".temp 27", ".temp 125"),
                      temperature_c=27)
    with pytest.raises(ValueError, match="include"):
        check_netlist("mirror", rendered("mirror").replace("nfet_tt.spice", "nfet_ff.spice"),
                      expected_includes=("models/invariant.spice", "models/nfet_tt.spice",
                                         "models/pfet_tt.spice"))


def test_unresolved_or_injected_paths_rejected() -> None:
    with pytest.raises(ValueError):
        render((REV / "branch_diode_mirror.cir.in").read_text(encoding="utf-8"),
               **{**ARGS, "invariant_path": 'bad"\nVFAKE a 0 1'})
    with pytest.raises(ValueError):
        check_netlist("mirror", (REV / "branch_diode_mirror.cir.in").read_text(encoding="utf-8"))


def test_kcl_tolerance_and_invalid_current() -> None:
    assert kcl_tolerance([1e-6, 1e-6, 2e-6]) == pytest.approx(3e-12 + 4e-9)
    with pytest.raises(ValueError):
        kcl_tolerance([float("nan")])


def test_bounded_locator_covered_and_budgeted() -> None:
    records, result = locate_boundary(lambda gate: gate - 0.63)
    assert result == "covered"
    assert len(records) <= 7
    assert min(abs(f) for _, f in records) <= 0.05


def test_bounded_locator_negative_cases() -> None:
    records, result = locate_boundary(lambda gate: gate + 0.1)
    assert result == "unbracketed" and len(records) == 2
    records, result = locate_boundary(lambda gate: -gate + 0.6)
    assert result == "nonmonotone_endpoints" and len(records) == 2
    records, result = locate_boundary(lambda gate: {-0.0: -0.3, 1.2: 0.3, 0.6: 1.0}[gate])
    assert result == "nonmonotone_interval" and len(records) == 3
    records, result = locate_boundary(lambda gate: 100 * (gate - 0.619))
    assert result == "not_covered_within_budget" and len(records) == 7
    records, result = locate_boundary(lambda gate: float("nan"))
    assert result == "nonfinite_or_missing" and records == [(0.0, None)]


def test_static_checker_does_not_invoke_simulator(monkeypatch) -> None:
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("simulator launched"))
    check_plan()
    check_netlist("mirror", rendered("mirror"))
