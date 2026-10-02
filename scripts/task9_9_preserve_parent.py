"""File-only archival copy of the reviewed parent; never invokes subprocesses."""
from pathlib import Path
from hashlib import sha256
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "research/sky130/two_stage_ota/task9_9/freeze_candidate_successor"

def preserve():
    target = DEST / "parent_snapshot"
    target.mkdir(parents=True, exist_ok=False)
    paths = list((ROOT / "research/sky130/two_stage_ota/task9_9/freeze_candidate").rglob("*"))
    paths += list((ROOT / "src/circuitpilot").glob("task9_9_calibration_*.py"))
    paths += [ROOT/p for p in ("scripts/task9_9_prepare_freeze.py", "scripts/task9_9_calibration.py",
        "scripts/task9_9_freeze_audit.py", "tests/test_task9_9_calibration_readiness.py")]
    records = []
    for path in paths:
        if not path.is_file(): continue
        relative = path.relative_to(ROOT)
        copy = target / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
        records.append({"path": relative.as_posix(), "sha256_bytes": sha256(path.read_bytes()).hexdigest(),
                        "bytes": path.stat().st_size})
    (DEST / "parent_preservation.json").write_text(json.dumps({"parent_commit":
        "9a7492bac05d7c750f0636d5b827d22b8934bc0a", "files": records}, indent=2)+"\n", encoding="utf-8")

if __name__ == "__main__": preserve()
