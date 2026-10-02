# Freeze-before-execution review

Status: implementation candidate only. No final freeze, sample generation, real
ngspice execution, v3 adoption, Task 10, or GitHub push is authorized by this task.

The successor preserves parent commit `9a7492b` and the parent's candidate identity,
protocols and test reports. The evaluator, physical requirements, model domain,
topology, bounds, stimuli, corners and all historical ledgers are unchanged.

## Repairs included

- One 30 s interval covers backend start, PID persistence, wait and cleanup. Wait
  receives only the remaining time. Actual overruns are billed without truncation
  and halt; uncertain runtime remains unresolved.
- Global and cohort windows must fit the full reservation, both before reservation
  and after preparation/identity checks. Equality at the allowed limit is accepted.
- Persisted cohort lifecycles fix completed/terminated durations. Active manual
  waits count. Explicit review preserves the original start, including waiting.
  Global time never restarts; its end is persisted on termination or completion.
- A common versioned resolver separates all charged attempts from effective
  measurements. Only one specifically approved, identical host-I/O retry can
  replace a failed analysis for acceptance; the failure itself remains archived.
- Candidate-local model rejection after any valid prefix remains `model_invalid`,
  physical feasibility `undetermined`, no exact violation; remaining steps are
  linked `not_run`. Missing reliability gates still stop globally.

## Required user actions (none completed by this task)

1. Review and explicitly approve the final physical definition, successor identity,
   execution strategy and unchanged numeric plan; create a separate final freeze
   record. Templates are proposals, not approvals.
2. Separately approve generation of the 8 calibration and 4 holdout samples after
   freeze. No sample generator was called here. Commit exclusion registry, partition
   identity and sample hashes before execution.
3. Name an actual independent/user holdout custodian; encrypt and commit the sealed
   payload before calibration results. No custodian or seal is presumed to exist.
4. Approve the limited execution budget and fixed ledger/root/item identities.
   The initial purpose list must explicitly include `fixture_calibration` and
   `ota_calibration`; holdout is authorized by its separate opening record.
   Main: 558 processes, OP=378 (including AC's explicit OP), AC=180, transient=180.
   Including nontransferable reserves: 561, OP=380, AC=181, transient=181.
   Simulation 3600 s, global wall 10800 s, per-process 30 s; stage limits unchanged.
5. Approve each exceptional review or single host-I/O retry individually. No
   automatic retry. Missing evidence, unknown cost, coordinate/identity failure,
   syntax errors or timeout do not become retry-eligible merely by writing a note.
6. Approve opening holdout separately, with sufficient ledger-derived calibration
   coverage, intact prior seal, custodian commitments and no unresolved costs.

The previous downstream gates remain: independent discovery, fresh Full witness,
positive Hierarchical, six paired neighborhoods, natural boundary checks when
available, and separate Task 10 approval. Nothing here passes those gates.

## Minimal executable approval paths

File-only candidate check: `.venv/Scripts/python.exe -B scripts/task9_9_calibration.py`.
Execution remains blocked without separately approved records. Future authorized
execution uses `--execute --authorization RECORD --samples FILE --includes FILE`.
The same entry accepts one of:

- `--review-record RECORD`: archive an attempt-bound review; never resumes.
- `--retry-record RECORD`: one identical, receipt-bound host-I/O retry, then closeout
  and remaining fixed schedule; completed analyses are never rerun.
- `--model-clearance-record RECORD`: candidate-local, raw-evidence-bound review;
  all machine reliability gates must still pass, then skip that candidate's suffix.
- `--purpose ota_holdout --holdout-open-record RECORD`: independent opening approval
  checked before plaintext access, against the same ledger-derived resolver.

Retry `evidence_hash` is the canonical digest of the parent's stored receipt;
model clearance uses the digest of the archived measurement's `raw_file_hashes`.
Manual review uses the receipt digest. Every record binds the complete session
binding and has its own approval ID. JSON templates remain `proposal_only`.
The future execution record must also supply a unique `session_id` and the absolute
`final_freeze_record_path`, as well as the fixed ledger/output paths and approved
item hashes. Their absence is not filled or approved by this preparation task.

Uncatchable parent exits still cannot prove child termination/runtime. They retain
reservations and block startup; no generic recovery scheduler was introduced.

Tests are synthetic/mock or historical read-only replay, not new independent
calibration/holdout measurements or real OS fault injection. Real CLI routing is
tested with injected fake backends; future real ngspice behavior remains unverified.
