# Task 9.9 freeze-before-execution integration

Parent commit: `9a7492b`. Successor implementation candidate:
`56aba2c608d2b1fd69f1d2c4a021c5222e730778c637ffd7f587854a21953471`.
This is not an approved final benchmark identity.

## Changes and counterexamples

| Check | Implemented behavior |
| --- | --- |
| PID record 5 s + wait 29 s | Wait receives 25 s; an uncooperative mock returning after 34 s is billed 34 s and halted. |
| Global/cohort room <30 s, including 0.25 s left | Refuse launch; repeat check after preparation and identity work. |
| Exact 30 s interval/reservation boundary | Allowed; actual overhead beyond the boundary is not rounded away. |
| Successful exit after deadline / cleanup beyond deadline | Preserve OS status and actual cost, with invalid measurement/overrun and global halt. |
| Unknown termination/runtime | Retain reservation, unknown total and unresolved attempt; never substitute 30 s. |
| Completed probe phase, later OTA/report time | Probe end remains fixed; active-stage and global limits still apply. |
| Approved OP/AC/transient retry | Same evaluation/input, new run, both attempts charged and preserved; shared resolver supplies acceptance and subsequent gates. |
| Failed/unapproved/non-host-I/O retry | Cannot erase the failure or unblock acceptance. |
| Valid OP/corners followed by reliable model rejection | Preserve prefix, `model_invalid`, physical `undetermined`, `model_rejected`, linked suffix, no exact violation. |
| Reliability/identity/coordinate/evidence/cost defect | Global fail-closed; no candidate-local escape. |

Raw attempts and billing are independent of effective analysis measurements.
Fixture pass, OTA coverage, evaluation closeout and ledger holdout opening share
`task9_9_analysis_resolution_v2`. Historic global-stop links are retained, but only
legitimately resumed measurements or candidate-local terminal links supply current
analysis coverage. Per-cohort schedules are durably bound before execution.

CLI paths for review-only, one approved retry, candidate-local clearance and sealed
holdout opening are exercised with injected fake backends and real persistent ledger
logic. They are not real ngspice or OS fault-injection evidence. A plaintext identity
mismatch halts and never commits a holdout execution grant.

## Tests and integrity

Original suite: **378 passed** (`original_378_final.xml`). Successor integration:
**46 passed** (`integration_successor_final.xml`), including all complete synthetic
schedules and CLI paths; **424 passed total**. Final integration XML is bound to the
successor hash above, with unchanged source inventory at test start/end.
`readiness_verification.json` records the independent file-only integrity audit.
Earlier unsuccessful/superseded runs remain in this directory, including the two
cross-cohort coverage counterexamples in `integration_first.xml` and the corrected
CLI exception-preservation checks. They do not overwrite any parent report.

`integration_final.xml` is a superseded draft (43 passed, 1 failed): its new CLI
fixture forgot to authorize the fixture cohort, and the production runner correctly
refused it. A subsequent still-stale test run was stopped and recorded in
`aborted_integration_run.json`. Only the final identity-bound successor XML is
acceptance evidence; draft records are retained, not reclassified as passing.

The final integration cases exercise complete fixed 18+8×45+4×45 synthetic
schedules, reliable rejection, all three specifically approved retry reserves,
failed retries, time insufficiency, system errors and actual CLI record submission.
No Sobol generator or formal OTA calibration/holdout data is used in these cases.
The replay of the original suite includes its explicitly synthetic sampler tests.

Historical audit, parent source/artifact preservation, environment, budget bytes,
physical semantic hashes and executable/model file identities are checked by
`scripts/task9_9_freeze_audit.py`. B1 remains stopped/readiness=false; its ledger is
not reopened for writing or credited. The new session runner never uses B1 paths.

**New real ngspice starts: 0. New formal samples: 0. GitHub pushes: 0.**
All numerical budget limits and nontransferable reserves remain unchanged.

## Approval boundary

See `APPROVAL_SUMMARY.md` for the minimal executable paths and still-external
approvals: final definition/identity, post-freeze sample generation, actual holdout
custodian/seal, limited execution, exceptional review/single retry, and opening.
Templates are proposals, not user approvals. Real E2E behavior, independent
calibration, witness/discovery, subsequent validation and Task 10 are not verified
or authorized here. Local commit status is reported separately on handoff.

Conclusion: **eligible to request final freeze and limited calibration execution
approval**. No remaining implementation/integration blocker was found by these
checks. The external approvals and real-environment checks listed above remain
required; this conclusion is not execution authorization or independent validation.
