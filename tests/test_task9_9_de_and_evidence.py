"""Structured DE selection/resume and instrumentation tests; no ngspice."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess

import numpy as np
import pytest

from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.experiments.seeding import initialize_seeds
from circuitpilot.experiments.optimizers.task9_9_differential_evolution import CandidateV3DifferentialEvolution
from circuitpilot.task9_9_evaluator import evaluate_candidate
from circuitpilot.task9_9_evaluator import evaluate_stage
from circuitpilot.task9_9_evidence import (
    NODES, MODEL_FIELDS, electrical_lines, generate_candidate_netlist,
    model_columns, parse_stage_directory,
)
from circuitpilot.task9_9_fitness import ExactFitnessComparator, PartialSearchComparator
from circuitpilot.task9_9_model_validity import EvidenceProblem
from circuitpilot.task9_9_spec import ROOT, digest, constraint_ids, load_requirements
from task9_9_fixtures import bundle, parameters, stage


@pytest.fixture(autouse=True)
def no_processes(monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("Phase A subprocess launch forbidden"))


def frozen():
    return load_experiment_config(ROOT / "research/sky130/two_stage_ota/task7_frozen.yaml")


def optimizer(strategy="rand1bin", feedback_mode="full"):
    config = replace(frozen(), method="de", optimizer_config={"population_size": 4, "mutation": .8, "recombination": .7, "strategy": strategy})
    return CandidateV3DifferentialEvolution(config, initialize_seeds(9901), feedback_mode=feedback_mode)


def feedback(params, violation):
    result = evaluate_candidate(bundle())
    result.update(parameter_hash=digest(params), coverage_status="complete", mode="full",
                  feasibility_status="feasible" if violation == 0 else "measured_infeasible",
                  exact_robust_violation=violation, worst_corner_power_w=.001)
    result["exact_constraint_violation_vector"] = dict.fromkeys(constraint_ids(), 0.)
    result["exact_constraint_violation_vector"]["gain_min"] = violation
    result["partial_feedback"]["violation_lower_bound"] = violation
    return result


@pytest.mark.parametrize("strategy", ["rand1bin", "best1bin"])
def test_de_parent_trial_selects_comparator_and_resumes(tmp_path, strategy):
    de = optimizer(strategy)
    for index in range(4):
        candidate = de.ask()
        de.tell_evaluation(candidate, feedback(candidate, .1 + index))
    trial = de.ask()
    # Very small exact violation must replace parent independently of power.
    response = feedback(trial, 1e-12)
    de.tell_evaluation(trial, response)
    assert de._population[0] == trial
    assert de._fitness[0]["exact_robust_violation"] == 1e-12
    pending = de.ask()
    path = tmp_path / "de.json"
    de.save_state(path)
    restored = optimizer(strategy)
    restored.load_state(path)
    response = feedback(pending, 0)
    de.tell_evaluation(pending, response)
    restored.tell_evaluation(pending, response)
    assert de.ask() == restored.ask()
    assert de._fitness == restored._fitness
    with pytest.raises(Exception, match="scalar tell is disabled"):
        de.tell({}, {}, 0., "success")


def test_de_feasible_trial_always_beats_valid_infeasible_parent():
    de = optimizer()
    for _ in range(4):
        candidate = de.ask()
        de.tell_evaluation(candidate, feedback(candidate, 1e-30))
    trial = de.ask()
    response = feedback(trial, 0)
    response["worst_corner_power_w"] = .0015
    de.tell_evaluation(trial, response)
    assert de._fitness[0]["feasibility_status"] == "feasible"


def test_partial_pair_uses_partial_comparator_without_coverage_precedence():
    de = optimizer()
    for _ in range(4):
        candidate = de.ask()
        de.tell_evaluation(candidate, feedback(candidate, 1))
    trial = de.ask()
    partial = evaluate_candidate(bundle())
    partial.update(parameter_hash=digest(trial), feasibility_status="measured_infeasible")
    partial["partial_feedback"]["violation_lower_bound"] = .1
    de.tell_evaluation(trial, partial)
    assert de._fitness[0]["coverage_status"] == "partial"
    # This is Full-mode partial evidence, not a Hierarchical/Full mixture.
    pending = de.ask()
    mixed = feedback(pending, .1)
    mixed["mode"] = "hierarchical"
    with pytest.raises(Exception, match="mixed feedback forbidden"):
        de.tell_evaluation(pending, mixed)


def test_partial_comparator_antisymmetry_and_transitivity():
    rng = np.random.default_rng(9902)
    examples = []
    for i in range(20):
        result = evaluate_candidate(bundle())
        result["partial_feedback"].update(violation_lower_bound=float(rng.uniform()), passed_stages=int(rng.integers(45)))
        examples.append(result)
    cmp = PartialSearchComparator()
    for _ in range(100):
        a,b,c = (examples[int(i)] for i in rng.integers(20, size=3))
        assert cmp.compare(a,b) == -cmp.compare(b,a)
        if cmp.compare(a,b) <= 0 and cmp.compare(b,c) <= 0: assert cmp.compare(a,c) <= 0


@pytest.mark.parametrize("kind", ["op", "ac", "transient"])
def test_candidate_instrumentation_preserves_electrical_lines(kind):
    config = frozen().circuit_config
    netlist = generate_candidate_netlist(kind, base_config=config, corner_id="tt__nominal", parameters=parameters(),
        include_paths=("inv", "nfet", "pfet"), output_directory="output")
    assert "linearize" not in netlist
    assert "set numdgt=17" in netlist
    assert "XM1 mirror vin_minus tail 0" in netlist
    if kind == "transient":
        assert "terminal_trace.dat" in netlist
        assert "v(mirror)" in netlist
    if kind == "ac": assert "\nop\n" in netlist and "ac_bias_devices.dat" in netlist


def _write_table(path, scale, columns, rows):
    path.write_text(" ".join([scale, *columns]) + "\n" + "\n".join(" ".join(f"{v:.17g}" for v in row) for row in rows) + "\n")


def synthetic_op_directory(tmp_path, kind="op"):
    config = frozen().circuit_config
    primitive = config.model.pdk_root / "libs.ref/sky130_fd_pr/spice"
    includes = (str(config.model.invariant_path).replace("\\", "/"),
        (primitive / "sky130_fd_pr__nfet_01v8__tt.corner.spice").as_posix(),
        (primitive / "sky130_fd_pr__pfet_01v8__tt.corner.spice").as_posix())
    netlist = generate_candidate_netlist(kind, base_config=config, corner_id="tt__nominal", parameters=parameters(),
        include_paths=includes, output_directory=str(tmp_path))
    (tmp_path / "circuit.cir").write_text(netlist, encoding="utf-8")
    (tmp_path / "ngspice.log").write_text("Doing analysis at TEMP = 27\n")
    measured = stage()
    _write_table(tmp_path / ("op_nodes.dat" if kind == "op" else "ac_bias_nodes.dat"), "vdd", [f"v({x})" for x in NODES] + ["i(VDD)"],
        [[0., *[measured["nodes"][x] for x in NODES], -1e-4]])
    _write_table(tmp_path / ("op_devices.dat" if kind == "op" else "ac_bias_devices.dat"), "vdd", model_columns(config),
        [[0., *[row[field] for row in measured["devices"].values() for field in MODEL_FIELDS]]])
    hashes = {p.name: sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    return config, hashes


@pytest.mark.parametrize("kind", ["ac", "transient"])
def test_complete_synthetic_raw_format_parser_and_evaluator(tmp_path, kind):
    config, _ = synthetic_op_directory(tmp_path, kind)
    if kind == "ac":
        frequencies = [10 * 10 ** (i/30) for i in range(271)]
        rows = [[f, 40 - 20*max(0,np.log10(f/1e4)), -120*min(1,f/1e6)] for f in frequencies]
        _write_table(tmp_path / "data.dat", "frequency", ["vdb(vout)", "180/pi*vp(vout)"], rows)
    else:
        data, trace = [], []
        for t in [i*2e-9 for i in range(2001)]:
            command = .8 if t < .5e-6 or t >= 2e-6 else 1.
            output = .8 + .2*np.clip((t-.55e-6)/.1e-6,0,1) - .2*np.clip((t-2.05e-6)/.1e-6,0,1)
            nodes = stage()["nodes"]
            nodes.update(vin_plus=command, vin_minus=output, vout=output)
            data.append([t,command,output])
            trace.append([t,*[nodes[name] for name in NODES],-1e-4])
        _write_table(tmp_path / "data.dat", "time", ["v(command)", "v(vout)"], data)
        _write_table(tmp_path / "terminal_trace.dat", "time", [f"v({x})" for x in NODES]+["i(VDD)"], trace)
    hashes = {p.name:sha256(p.read_bytes()).hexdigest() for p in tmp_path.iterdir()}
    parsed = parse_stage_directory(tmp_path, kind=kind, corner_id="tt__nominal", parameters=parameters(),
        base_config=config, run_id="synthetic_format_test", expected_file_hashes=hashes,
        process_status="success", returncode=0, process_seconds=0)
    result = evaluate_stage(parsed, corner_id="tt__nominal", kind=kind, parameter_hash=digest(parameters()))
    assert result["evaluation_status"] == "valid"
    assert all(value==0 for value in result["constraints"].values())


def test_real_format_parser_with_synthetic_exports(tmp_path):
    config, hashes = synthetic_op_directory(tmp_path)
    parsed = parse_stage_directory(tmp_path, kind="op", corner_id="tt__nominal", parameters=parameters(),
        base_config=config, run_id="synthetic_format_test", expected_file_hashes=hashes,
        process_status="success", returncode=0, process_seconds=0)
    assert parsed["measurement_status"] == "parsed"
    assert parsed["metrics"]["dc_power_w"] == pytest.approx(.00018)
    assert len(parsed["devices"]) == 7


def test_parser_rejects_modified_control_or_stale_raw_file(tmp_path):
    config, hashes = synthetic_op_directory(tmp_path)
    netlist = tmp_path / "circuit.cir"
    netlist.write_text(netlist.read_text(encoding="utf-8").replace("\nquit\n", "\nlinearize\nquit\n"), encoding="utf-8")
    hashes[netlist.name] = sha256(netlist.read_bytes()).hexdigest()
    with pytest.raises(EvidenceProblem, match="unapproved commands"):
        parse_stage_directory(tmp_path, kind="op", corner_id="tt__nominal", parameters=parameters(),
            base_config=config, run_id="synthetic_format_test", expected_file_hashes=hashes,
            process_status="success", returncode=0, process_seconds=0)
