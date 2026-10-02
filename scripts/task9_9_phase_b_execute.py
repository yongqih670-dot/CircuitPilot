"""Single approved serial development session. No probing or direct SPICE call.

Only DevelopmentRunner may launch; never retries automatically. Reinvocation
after any recorded attempt only reports the existing session, not a reset or
an onsite-fix/retry workflow.
"""

from hashlib import sha256
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from circuitpilot.experiments.config import load_experiment_config
from circuitpilot.task9_protocol import CORNER_BY_ID
from circuitpilot.task9_9_development_runner import (
    DEVELOPMENT_ORDER, DevelopmentLedger, DevelopmentRunner, RealNgspiceBackend,
    RUNNER_VERSION, exception_record, load_development_plan,
)
from circuitpilot.task9_9_evaluator import evaluate_stage
from circuitpilot.task9_9_spec import IDENTITY_DIRECTORY, candidate_identity_hash, digest
from task9_9_phase_b import LEDGER_PATH, OUTPUT_ROOT, read_b0_suite, verify_parent_records, write_json


def json_evidence(value):
    if isinstance(value,bytes): return {"__bytes_base64__":base64.b64encode(value).decode("ascii")}
    if isinstance(value,dict): return {key:json_evidence(item) for key,item in value.items()}
    if isinstance(value,(tuple,list)): return [json_evidence(item) for item in value]
    return value


def check_before_start(auth: dict, environment: dict) -> dict:
    identity=candidate_identity_hash()
    if auth["candidate_benchmark_hash"]!=identity or auth["runner_version"]!=RUNNER_VERSION:
        raise RuntimeError("authorized successor identity differs")
    for name,key in (("environment.json","environment_sha256"),("b0_test_summary.json","b0_test_summary_sha256")):
        if sha256((IDENTITY_DIRECTORY/name).read_bytes()).hexdigest()!=auth[key]:
            raise RuntimeError(f"authorized evidence changed: {name}")
    read_b0_suite("b0_original_194.xml",194)
    read_b0_suite("b0_lifecycle_regression.xml",None)
    integrity=verify_parent_records()
    executable=Path(environment["executable_path"])
    if sha256(executable.read_bytes()).hexdigest()!=auth["executable_hash"]:
        raise RuntimeError("executable identity changed (no version process used)")
    for model in environment["model_fragments"].values():
        for row in model["files"]:
            raw=Path(row["path"]).read_bytes()
            if len(raw)!=row["bytes"] or sha256(raw).hexdigest()!=row["sha256"]:
                raise RuntimeError("staged model identity changed")
    if auth["ledger_path"]!=LEDGER_PATH or auth["output_root"]!=OUTPUT_ROOT:
        raise RuntimeError("single session paths differ")
    # Git is a non-simulator read-only prerequisite, not a free SPICE probe.
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    names=["research/sky130/two_stage_ota/task9_9/phase_b/development_authorization.json",
        "research/sky130/two_stage_ota/task9_9/phase_b/benchmark_v3_candidate.yaml",
        "research/sky130/two_stage_ota/task9_9/phase_b/environment.json",
        "research/sky130/two_stage_ota/task9_9/phase_b/b0_test_summary.json",
        "scripts/task9_9_phase_b_execute.py","src/circuitpilot/task9_9_development_runner.py"]
    subprocess.check_output(["git","ls-files","--error-unmatch",*names],cwd=ROOT,text=True)
    if subprocess.run(["git","diff","--quiet","HEAD","--",*names],cwd=ROOT).returncode:
        raise RuntimeError("repair/identity/authorization must be committed before the first start")
    status=subprocess.check_output(["git","status","--porcelain"],cwd=ROOT,text=True)
    return {"prelaunch_commit":commit,"working_tree_status_before_b1":status,**integrity,
        "candidate_benchmark_hash":identity,"authorization_hash":digest(auth),"unbilled_ngspice_probes":0}


def archive_models(environment: dict) -> None:
    for process,model in environment["model_fragments"].items():
        directory=IDENTITY_DIRECTORY/"evidence_models"/process
        directory.mkdir(parents=True,exist_ok=True)
        for row in model["files"]:
            destination=directory/Path(row["path"]).name
            if destination.exists() and sha256(destination.read_bytes()).hexdigest()!=row["sha256"]:
                raise RuntimeError("archived model copy differs; do not overwrite")
            if not destination.exists(): shutil.copyfile(row["path"],destination)


def manifest() -> dict:
    files=[]
    for path in sorted(IDENTITY_DIRECTORY.rglob("*")):
        if (not path.is_file() or path.name=="evidence_manifest.json"
                or path.name.endswith(("-wal","-shm","-journal"))): continue
        raw=path.read_bytes()
        files.append({"path":path.relative_to(IDENTITY_DIRECTORY).as_posix(),"bytes":len(raw),"sha256":sha256(raw).hexdigest()})
    return {"schema_version":"task9_9_phase_b_evidence_manifest_v1","candidate_benchmark_hash":candidate_identity_hash(),
        "files":files,"file_count":len(files),"inventory_sha256":digest(files)}


def main() -> None:
    auth=json.loads((IDENTITY_DIRECTORY/"development_authorization.json").read_text())
    environment=json.loads((IDENTITY_DIRECTORY/"environment.json").read_text())
    preflight=check_before_start(auth,environment)
    ledger_path=(ROOT/LEDGER_PATH).resolve()
    if (IDENTITY_DIRECTORY/"development_results.json").exists():
        print("Existing development session report; no new start or budget reset.")
        print((IDENTITY_DIRECTORY/"development_results.json").read_text())
        return
    archive_models(environment)
    ledger=DevelopmentLedger(ledger_path,auth,backend_kind="real_ngspice")
    backend=RealNgspiceBackend(Path(environment["executable_path"]),auth)
    runner=DevelopmentRunner(ledger,backend)
    experiment=load_experiment_config(ROOT/"research/sky130/two_stage_ota/task7_frozen.yaml")
    stages={design:[] for design in ("task9_7_development_best","frozen_bounds_midpoint")}
    exceptions=[]
    stop_reason=None
    existing=ledger._all()
    if existing:
        stop_reason="existing attempts require explicit reconciliation; no automatic resumed process"
    try:
        if not existing:
            for design,corner,kind in DEVELOPMENT_ORDER:
                print(json.dumps({"next_primary":[design,corner,kind],"plan_process_limit":14}),flush=True)
                try:
                    process=CORNER_BY_ID[corner].process_corner
                    measured=runner.execute(design,corner,kind,base_config=experiment.circuit_config,
                        include_paths=tuple(environment["model_fragments"][process]["include_paths"]),
                        output_root=ROOT/OUTPUT_ROOT)
                    stages[design].append(measured)
                    directory=Path(ledger.receipt(measured["run_id"])["output_directory"])
                    evaluated=evaluate_stage(measured,corner_id=corner,kind=kind,parameter_hash=measured["parameter_hash"])
                    write_json(directory/"parsed_result.json",json_evidence(measured))
                    write_json(directory/"stage_evaluation.json",json_evidence(evaluated))
                    print(json.dumps({"run_id":measured["run_id"],"process_status":measured["process_status"],
                        "measurement_status":measured.get("measurement_status"),"evaluation_status":evaluated["evaluation_status"],
                        "process_seconds":measured["process_seconds"]}),flush=True)
                    if evaluated["evaluation_status"]!="valid" or ledger.totals()["halt_reason"]:
                        stop_reason=ledger.totals()["halt_reason"] or evaluated["evaluation_status"]
                        break
                except BaseException as exc:
                    exceptions.append({"case":[design,corner,kind],"primary":exception_record(exc),
                        "lifecycle":getattr(exc,"task9_9_lifecycle",None)})
                    stop_reason=f"{type(exc).__name__}: {exc}"
                    try: ledger.halt("B1 execution exception; no further process or retry")
                    except BaseException as secondary:
                        exceptions[-1]["secondary_reporting_error"]=exception_record(secondary)
                    break
        totals=ledger.totals()
        per_design={}
        for design,observed in stages.items():
            if totals["has_fee_uncertainty"] or existing:
                per_design[design]={"benchmark_result":None,"reason":"unresolved accounting or prior attempts require review",
                    "feasibility_status":"undetermined","coverage_status":"partial","exact_robust_violation":None}
            else:
                per_design[design]=runner.evaluate_development(design,observed)
                per_design[design]["has_actual_attempts"]=bool(observed)
                if not observed: per_design[design]["development_execution_status"]="not_started"
        attempts=ledger._all()
        first=ledger._meta("first_started")
        elapsed_wall=0 if first is None else time.time()-first
        planned={tuple(row) for row in DEVELOPMENT_ORDER}
        attempted={(row["design_id"],row["corner_id"],row["kind"]) for row in attempts if row["retry_of"] is None}
        summary={"schema_version":"task9_9_phase_b_development_results_v1","scope":"controlled_development_E2E_only",
            "data_tier":"development","development_sample":True,"independent_witness":False,
            "candidate_benchmark_hash":candidate_identity_hash(),"runner_version":RUNNER_VERSION,
            "preflight":preflight,"authorization_hash":digest(auth),"plan_hash":auth["plan_hash"],
            "plan_file_sha256":auth["plan_file_sha256"],"environment_sha256":auth["environment_sha256"],
            "ledger_path":LEDGER_PATH,"output_root":OUTPUT_ROOT,"attempts":attempts,
            "completed_valid_primary_analyses":sum(row["retry_of"] is None and row["measurement_status"]=="valid" for row in attempts),
            "primary_attempts":sum(row["retry_of"] is None for row in attempts),
            "real_ngspice_starts":None if totals["has_start_uncertainty"] else totals["observed_started_processes"],
            "known_started_processes":totals["observed_started_processes"],"ledger_totals":totals,
            "known_charged_simulator_seconds":totals["actual_process_seconds"],
            "accumulated_simulator_seconds":totals["actual_process_seconds"] if totals["budget_verified"] else None,
            "wall_seconds_from_first_start_intent":elapsed_wall,
            "unresolved_reservations_are_not_runtime_upper_bounds":True,
            "development_execution_status":"stopped" if stop_reason else runner.development_status()["development_execution_status"],
            "development_E2E_ready":not stop_reason and runner.development_status()["development_execution_status"]=="subset_complete",
            "stop_reason":stop_reason,"exceptions":exceptions,"per_design_benchmark_candidate_evaluation":per_design,
            "not_executed_primary_analyses":[list(row) for row in DEVELOPMENT_ORDER if row in planned-attempted],
            "not_executed_reason":stop_reason,"retries_approved_or_run":0,"automatic_retries":0,
            "full_15_corner_PVT_complete":False,"exact_full_robust_violation":None,
            "formal_validation_ready":False,"v3_adopted":False,"task10_gate":"BLOCKED","github_push_performed":False,
            "evidence_manifest":"evidence_manifest.json"}
        limits=load_development_plan()
        summary["budget_deviations"]=[]
        if totals["allocated_process_slots"]>14: summary["budget_deviations"].append("process limit exceeded")
        if totals["actual_process_seconds"]>420: summary["budget_deviations"].append("known time exceeds cumulative limit")
        if elapsed_wall>1800: summary["budget_deviations"].append("wall time exceeds limit")
        for field,value in totals["allocated_analysis_calls"].items():
            if value>limits["maximum_totals"][field]: summary["budget_deviations"].append(f"{field} exceeded")
        for row in attempts:
            if row["state"]=="finished" and row["process_seconds"]>30:
                summary["budget_deviations"].append(f"single-process time overrun: {row['run_id']}")
        if totals["has_fee_uncertainty"]: summary["budget_deviations"].append("unresolved fee: budget cannot be certified")
        write_json(IDENTITY_DIRECTORY/"development_results.json",json_evidence(summary))
        write_json(IDENTITY_DIRECTORY/"ledger_export.json",{"binding":ledger.binding,"attempts":attempts,"totals":totals,
            "events":[{"seq":row[0],"body":json.loads(row[1]),"hash":row[2]}
                      for row in ledger.connection.execute("SELECT seq,body,hash FROM events ORDER BY seq")]})
    finally:
        ledger.close()  # close/checkpoint WAL before archiving the database hash
    write_json(IDENTITY_DIRECTORY/"evidence_manifest.json",manifest())
    print(json.dumps({key:summary[key] for key in ("development_execution_status","development_E2E_ready",
        "real_ngspice_starts","primary_attempts","known_charged_simulator_seconds","stop_reason")},indent=2))


if __name__=="__main__": main()
