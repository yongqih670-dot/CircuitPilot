"""Pure parser/generator/preflight-gate checks; never launches ngspice."""

import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from task9_7_revision_2_runner import (  # noqa: E402
    FROZEN_TASK7_CONFIG, PREFLIGHT_CASES, _best_parameters,
    _device_record, _expected_export, _recover_performance_stage,
    parse_best_design, parse_wrdata, single_device_netlist,
)
from circuitpilot.experiments.config import load_experiment_config  # noqa: E402


def test_preflight_allocation_and_corner_coverage() -> None:
    assert len(PREFLIGHT_CASES) == 8
    assert {item[2].split("__")[0] for item in PREFLIGHT_CASES} == {
        "tt", "ss", "ff", "fs", "sf"}
    assert {item[3] for item in PREFLIGHT_CASES if item[0] == "branch"} == {
        "splitter", "mirror"}


@pytest.mark.parametrize("kind", ["nfet", "pfet"])
def test_single_device_source_and_model_vectors(kind: str) -> None:
    text = single_device_netlist(kind=kind, gate_v=0.9, drain_v=0.8,
        width_um=7, length_um=0.6, vdd_v=1.8, temperature_c=27,
        invariant="models/invariant.spice", nfet="models/nfet_tt.spice",
        pfet="models/pfet_tt.spice", op_output="out/op.dat",
        device_output="out/dev.dat")
    assert len(_expected_export(text, 0)) == 8
    assert len(_expected_export(text, 1)) == 7
    assert ("VDR d 0 DC 0.8" if kind == "nfet" else
            "VDR vdd d DC 0.8") in text
    assert ("VG g 0 DC 0.9" if kind == "nfet" else
            "VG vdd g DC 0.9") in text


def test_parser_rejects_swaps_missing_and_nonfinite(tmp_path: Path) -> None:
    path = tmp_path / "out.dat"
    path.write_text(" scale v(d) i(VS)\n 1 0.8 1e-5\n", encoding="ascii")
    assert parse_wrdata(path, ["v(d)", "i(VS)"]) == {"v(d)": 0.8, "i(VS)": 1e-5}
    with pytest.raises(ValueError):
        parse_wrdata(path, ["i(VS)", "v(d)"])
    path.write_text(" scale v(d) i(VS)\n 1 nan 1e-5\n", encoding="ascii")
    with pytest.raises(ValueError, match="nonfinite"):
        parse_wrdata(path, ["v(d)", "i(VS)"])


def test_pfet_coordinate_and_distinct_diagnostic_v2_margin() -> None:
    model = "sky130_fd_pr__pfet_01v8"
    internal = {f"@m.xprobe.m{model}[{key}]": value for key, value in {
        "id": 1e-5, "vgs": 0.9, "vds": 0.8, "vth": 0.7,
        "vdsat": 0.800005, "gm": 1e-4, "gds": 1e-6}.items()}
    op = {"v(d)": 1.0, "v(g)": 0.9, "v(s)": 1.8,
          "v(vdd)": 1.8, "i(VS)": 1e-5}
    record = _device_record("xprobe", model, ("d", "g", "s", "vdd"), op, internal)
    assert record["external_signed_vgs_v"] == pytest.approx(-0.9)
    assert record["external_oriented_gate_v"] == pytest.approx(0.9)
    assert record["model_gate_coordinate_matches_external_oriented"]
    assert record["diagnostic_model_saturation_10vntol"] is True
    assert record["v2_saturation_margin_1uv"] is False


def test_best_identity_and_read_only_raw_parser_regression() -> None:
    assert len(_best_parameters()) == 12
    historical = ROOT / "research_runs/task9_6_phase_b/audit/ss__high_v_low_t"
    parsed = parse_best_design(historical, "ss__high_v_low_t")
    assert len(parsed["devices"]) == 7
    assert parsed["v2_op_region_pass"] is False
    assert "model_internal_raw" in parsed["devices"]["input_minus"]


def test_read_only_full_stage_reparse_regression() -> None:
    frozen = load_experiment_config(FROZEN_TASK7_CONFIG)
    source = ROOT / "research_runs/task9_6_phase_b/promotions/batch_07/raw/tt__nominal"
    for kind in ("op", "ac", "transient"):
        stage = _recover_performance_stage(source / kind, "tt__nominal", kind, frozen)
        assert stage["error"] is None
        assert stage["reported_temperature_c"] == pytest.approx(27)
