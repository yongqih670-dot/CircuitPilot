"""Additive file-only freeze/preparation; no execution or sampling entry point."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT/"src"))
from circuitpilot.task9_9_spec import SPEC_DIRECTORY,digest
from circuitpilot.task9_9_calibration_protocol import ProtocolError
DEST=SPEC_DIRECTORY/"final_freeze_preparation"
SUCCESSOR=SPEC_DIRECTORY/"freeze_candidate_successor"
BASELINE="89559d28fe684b085733b59ff03f32882ce0ab73"
CANDIDATE="56aba2c608d2b1fd69f1d2c4a021c5222e730778c637ffd7f587854a21953471"
VERSION="task9_9_file_only_final_preparation_v1"

def read(path):return json.loads(Path(path).read_text(encoding="utf-8"))

def load_module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def byte_hash(path):return sha256(Path(path).read_bytes()).hexdigest()

def write_new(name,value):
    path=DEST/name
    if not path.resolve().is_relative_to(DEST.resolve()):raise ProtocolError("new-artifact path only")
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x",encoding="utf-8",newline="\n") as stream:
        json.dump(value,stream,sort_keys=True,indent=2,allow_nan=False);stream.write("\n")
    return path

def current_head():
    git=ROOT/".git"
    if not git.is_dir():raise ProtocolError("unsupported repository layout")
    head=(git/"HEAD").read_text().strip()
    if not head.startswith("ref: "):return head
    ref=head[5:];path=(git/ref).resolve()
    if not path.is_relative_to(git.resolve()):raise ProtocolError("invalid git ref")
    if path.is_file():return path.read_text().strip()
    for line in (git/"packed-refs").read_text().splitlines():
        if not line.startswith(("#","^")) and line.endswith(" "+ref):return line.split()[0]
    raise ProtocolError("baseline ref unresolved")

@contextmanager
def no_execution():
    from circuitpilot.task9_9_calibration_session import Ledger,RealBackend
    original=subprocess.Popen,Ledger.__init__,RealBackend.start
    calls=[]
    def forbidden(*args,**kwargs):
        calls.append("forbidden_execution_or_ledger");raise ProtocolError("file-only task: execution/ledger forbidden")
    subprocess.Popen=forbidden;Ledger.__init__=forbidden;RealBackend.start=forbidden
    try:yield calls
    finally:subprocess.Popen,Ledger.__init__,RealBackend.start=original

def verify():
    """Do not call freeze_audit.audit(), which overwrites its old readiness file."""
    with no_execution() as blocked:
        cli=load_module("reviewed_calibration_entry",ROOT/"scripts/task9_9_calibration.py")
        manifest,environment=cli.verify_candidate()
        if manifest["implementation_candidate_hash"]!=CANDIDATE:raise ProtocolError("unapproved candidate identity")
        plan=read(SUCCESSOR/"calibration_holdout_plan.json")
        template=read(SUCCESSOR/"final_definition_template.json")
        actual=cli.expected_final_definition(manifest,environment,plan)
        if actual!=template["definition"] or digest(actual)!=template["proposed_definition_sha256_not_approved_final_hash"]:
            raise ProtocolError("reviewed final definition/template differs")
        readiness=read(SUCCESSOR/"readiness_verification.json")
        for record in readiness["test_suites"]:
            path=SUCCESSOR/record["path"];suite=ET.parse(path).getroot().find("testsuite")
            if byte_hash(path)!=record["sha256"] or int(suite.get("tests"))!=record["passed"] or any(int(suite.get(k,"0")) for k in ("errors","failures","skipped")):
                raise ProtocolError("reviewed test evidence changed")
        if readiness["implementation_candidate_hash"]!=CANDIDATE or readiness["original_378_passed"]!=378 or readiness["new_tests_passed"]!=46:
            raise ProtocolError("reviewed 424-test identity differs")
        replay=load_module("historical_b2_read_only",SPEC_DIRECTORY/"phase_b_2/audit_read_only.py")
        with replay.no_process_starts() as replay_blocked:facts=replay.audit()
        if replay_blocked:raise ProtocolError("history attempted execution")
        b2=read(SPEC_DIRECTORY/"phase_b_2/closeout_manifest.json")
        for row in b2["files"]:
            if byte_hash(SPEC_DIRECTORY/"phase_b_2"/row["path"])!=row["sha256"]:raise ProtocolError("B2 history changed")
        preservation=read(SUCCESSOR/"parent_preservation.json")
        for row in preservation["files"]:
            if byte_hash(SUCCESSOR/"parent_snapshot"/row["path"])!=row["sha256_bytes"]:raise ProtocolError("parent archive changed")
            if row["path"].startswith("research/") and byte_hash(ROOT/row["path"])!=row["sha256_bytes"]:
                raise ProtocolError("parent record changed")
        if blocked:raise ProtocolError("unexpected blocked attempt")
    return {"status":"PASS","definition":actual,"final_benchmark_hash":digest(actual),
        "implementation_candidate_hash":CANDIDATE,"environment_hash":digest(environment),
        "plan_byte_hash":byte_hash(SUCCESSOR/"calibration_holdout_plan.json"),"plan_semantic_hash":digest(plan),
        "historical_protected_files_verified":facts["protected_files_unchanged"],"B2_files_verified":len(b2["files"]),
        "parent_archive_files_verified":len(preservation["files"]),"B1_ledger_sha256":facts["ledger_sha256"],
        "historical_B1_outcome":facts["historical_B1_outcome"],"reviewed_test_count":424,
        "real_ngspice_starts":0,"real_ledger_initialized":False,"blocked_execution_attempts":0}

def freeze():
    if current_head()!=BASELINE:raise ProtocolError("freeze baseline commit differs; do not update approval")
    evidence=verify()
    paths=[p for p in (ROOT/"research/sky130/two_stage_ota").rglob("*") if p.is_file() and not p.is_relative_to(DEST)]
    paths += list((ROOT/"src/circuitpilot").rglob("*.py"))
    inventory=[{"path":p.relative_to(ROOT).as_posix(),"bytes":p.stat().st_size,"sha256":byte_hash(p)} for p in sorted(set(paths))]
    write_new("protected_inventory.json",{"schema_version":VERSION,"baseline_commit":BASELINE,"files":inventory})
    write_new("pre_freeze_verification.json",evidence)
    utc=datetime.now(timezone.utc);local=utc.astimezone(timezone(timedelta(hours=8)))
    record={"schema_version":"task9_9_final_definition_pending_validation_v1","status":"approved",
        "approval_record_id":"user_task9_9_final_definition_2026_10_03","approval_source":"USER_AUTHORIZATION.md",
        "approval_source_sha256":byte_hash(DEST/"USER_AUTHORIZATION.md"),"baseline_commit":BASELINE,
        "frozen_at_utc":utc.isoformat(),"frozen_at_asia_shanghai":local.isoformat(),
        "implementation_candidate_hash":CANDIDATE,"definition":evidence["definition"],
        "final_benchmark_hash":evidence["final_benchmark_hash"],"final_definition_approved":True,
        "validation_status":"pending_independent_validation","v3_adopted":False,"task10_authorized":False,
        "real_simulation_authorized":False,"real_ledger_initialization_authorized":False,
        "generation_authorization":"conditional_on_committed_freeze_complete_registry_and_established_custody",
        "holdout_opening_authorized":False,"retry_authorized":False,"local_model_clearance_authorized":False,
        "pre_freeze_verification_sha256":byte_hash(DEST/"pre_freeze_verification.json"),
        "protected_inventory_sha256":byte_hash(DEST/"protected_inventory.json"),
        "preparation_tool_sha256_utf8_lf":sha256(Path(__file__).read_text().replace("\r\n","\n").encode()).hexdigest()}
    write_new("final_freeze_record.json",record)
    return {"status":"final_definition_frozen_pending_independent_validation","final_benchmark_hash":record["final_benchmark_hash"],
            "freeze_record_canonical_hash":digest(record),"freeze_record_byte_sha256":byte_hash(DEST/"final_freeze_record.json"),
            "real_ngspice_starts":0,"real_ledger_initialized":False}

if __name__=="__main__":
    from argparse import ArgumentParser
    parser=ArgumentParser(description=__doc__);parser.add_argument("command",choices=("verify","freeze"))
    args=parser.parse_args();print(json.dumps(freeze() if args.command=="freeze" else verify(),indent=2))
