"""New review report; replays protected history without writing or starting processes."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT/"src"))
from circuitpilot.task9_9_spec import SPEC_DIRECTORY, digest

DEST = SPEC_DIRECTORY/"freeze_candidate"


def module_at(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def audit():
    replay = module_at("protected_b2_replay", SPEC_DIRECTORY/"phase_b_2/audit_read_only.py")
    with replay.no_process_starts() as blocked:
        facts = replay.audit()
        b2 = json.loads((SPEC_DIRECTORY/"phase_b_2/closeout_manifest.json").read_text())
        for row in b2["files"]:
            path = SPEC_DIRECTORY/"phase_b_2"/row["path"]
            if len(path.read_bytes()) != row["bytes"] or sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise RuntimeError("B2 protected record changed")
        verify = module_at("prospective_calibration_entry", ROOT/"scripts/task9_9_calibration.py")
        manifest, environment = verify.verify_candidate()
    if blocked: raise RuntimeError("forbidden process attempted during audit")
    suites = []
    for name in ("affected_original_tests.xml", "additional_original_26.xml", "mock_control_tests_final.xml"):
        path = DEST/name; suite = ET.parse(path).getroot().find("testsuite")
        if any(int(suite.get(k, "0")) for k in ("failures", "errors", "skipped")):
            raise RuntimeError("required test record is not all-pass")
        suites.append({"path": name, "passed": int(suite.get("tests")), "sha256": sha256(path.read_bytes()).hexdigest()})
    record = {"status": "no_simulation_preparation_complete", "implementation_candidate_hash": manifest["implementation_candidate_hash"],
              "final_benchmark_hash": None, "new_real_ngspice_starts": 0, "new_formal_OTA_samples": 0,
              "historical_protected_files_verified": facts["protected_files_unchanged"],
              "B2_files_verified": len(b2["files"]), "historical_B1_outcome": facts["historical_B1_outcome"],
              "historical_B1_ledger_sha256": facts["ledger_sha256"], "historical_B1_attempts": len(facts["attempts"]),
              "historical_engine_identity": facts["candidate_hash"], "environment_hash": digest(environment),
              "test_suites": suites, "prior_220_and_B2_35_passed": sum(r["passed"] for r in suites[:2]),
              "new_tests_passed": suites[-1]["passed"], "test_data_tier": "synthetic_mock_and_read_only_historical_replay",
              "v3_adopted": False, "task10_authorized": False, "github_push_authorized": False,
              "final_freeze_or_execution_approved": False,
              "conclusion": "eligible_to_request_final_definition_identity_and_calibration_execution_approval",
              "real_behavior_unverified": ["new_fixture_actual_ngspice_export", "new_adapter_real_OS_fault_cleanup",
                   "post_freeze_independent_OTA_coverage", "external_holdout_custody_and_opening"]}
    (DEST/"readiness_verification.json").write_text(json.dumps(record, sort_keys=True, indent=2)+"\n", encoding="utf-8", newline="\n")
    print(json.dumps(record, indent=2))


if __name__ == "__main__": audit()
