# Task 9.9 A.1 — execution, evidence and accounting contract

Status: **implementation candidate only**. Development budget is still an
unapproved proposal. This revision authorizes no real simulator process, no
calibration/search/formal validation, no benchmark adoption, no Task 10 and no
GitHub push. The parent Phase A files remain in their original locations;
`phase_a_1/` holds the additive identity, tests, replay and documentation.

## Parser → evaluator → executor

`parse_stage_directory()` returns a sealed measured stage or raises
`StageAttemptError`, an `EvidenceProblem` subclass containing `.attempt`.
This attempt retains run identity, raw artifact bytes/hashes, process status,
return code, actual charges, measurement status and `evidence_issues`. Its
physical fields remain empty/unvalidated. It is **not** a physics penalty.

Timeout, nonzero exit, or an error anywhere in the complete log takes primary
`simulation_error` precedence, including exit=0/PPerror followed by successful
commands. Missing/empty/hash-mismatched/bad-column/nonfinite files remain
secondary evidence issues. A successful process lacking required exports is
`missing_evidence`; damaged but complete exports are `measurement_invalid`.
Process, measurement and evaluation statuses are independent: successful OS
exit does not imply a valid measurement. The evaluator preserves these issues
and emits no physical constraint components for an invalid stage.

The runner catches `StageAttemptError`, retains its attempt, reconciles costs
independently, and stops on an invalid measurement/model state. Unexpected
parser exceptions propagate after preserving the charge and raw archive.
`AccountingProtocolError` is a fatal **protocol** exception, not one of the
physical/evidence classifications. It must never be converted to feasibility,
violation, missing data, a negative fee or an optimizer response. A supplied
authority is halted on malformed accounting; the runner also halts when a
parser tries to change its authoritative receipt. A finished but unparsed
attempt blocks the next start, including a crash during evidence archiving.

## Accounting and durable recovery

`process_calls` is an explicit nonnegative built-in integer, excluding bool,
float, strings and absent values. `process_seconds` is an explicit finite,
nonnegative int/float, excluding bool/strings/NaN/infinity. Invalid inputs raise
a protocol error without coercion, absolute value, truncation or a zero default.
Started failed/timeout attempts consume a process; positively confirmed
not-started attempts have actual calls=0/time=0. A not-started reservation still
consumes its allocation slot conservatively; this cannot credit another case.
Synthetic zero-time records are permitted and identified by `source_kind`.
Real zero-time records require an authoritative receipt, not a synthetic flag.

SQLite `BEGIN IMMEDIATE`, `synchronous=FULL` and WAL persist each reservation
before output setup/spawn. A hash-chained append-only event table records every
transition. Reconstructed event snapshots must equal current attempt/metadata
rows. Separate connections serialize reservations; this runner intentionally
allows only one unresolved process at a time. It does not claim parallel
simulator scheduling support. Each attempt has a UUID and exclusive directory;
exports use that process's working directory, never old/fallback outputs. This
also avoids changing circuits just to accommodate paths containing spaces.

Ledger binding includes the candidate hash, unchanged plan raw/canonical hashes,
authorization record/hash, executable hash and backend domain. Fake authority
cannot certify `real_ngspice` data. Real fees and unique complete attempt
coverage are verified against the ledger; superseded failures and retry costs
are recovered from receipts, not invented physical measurements. Conflicting
duplicate reconciliation or omitted/duplicated receipts halts. Equal terminal
reconciliation is idempotent. Cost totals cannot be reset by reopening a ledger.

Crash states `reserved/start_intent/started` retain the entire timeout reservation
and block starts. Absent files do not prove a process died. A trusted host
observer must provide the same run_id/PID, termination confirmation and evidence
reference. Unknown state retains the reservation. Confirmed termination with
unknown elapsed time consumes the full 30 seconds conservatively and records
that basis. Recovery alone does not clear a safety stop or authorize a new run.
The host observer is an explicit trust boundary; no automatic PID-based
recovery adapter has been claimed or exercised in a real OS environment.

Process timeout uses the remaining 30-second start-to-wait window, then
terminate/kill confirmation. Termination overhead is charged, never truncated.
If elapsed time exceeds the reservation, the overrun is recorded and execution
halts; this is a deviation, not an extended allowance. Unconfirmed termination
retains the reservation. Interruptions retain their unresolved process state
for explicit host reconciliation; they do not trigger a duplicate start.

## Unchanged development allocation and stop rules

Exactly two designs: archived Task 9.7 development best and deterministic
physical midpoint of the twelve frozen bounds. Exactly two corners per design:
TT nominal and FF high-V/low-T. Each independently issues OP, AC and transient.
AC issues an additional explicit OP inside its process. No design tuning.

| Allocation | Processes | OP | AC | Transient |
| --- | ---: | ---: | ---: | ---: |
| Primary | 12 | 8 | 4 | 4 |
| Nontransferable retry reserve | 2 | 2 | 1 | 0 |
| Maximum | 14 | 10 | 5 | 4 |

Cumulative simulator time 420 s; wall time 1800 s from persisted first start
intent (conservatively before the first process); timeout 30 s. Full timeout is
reserved before every start against cumulative and wall limits. The budget
file bytes and in-memory plan must match the frozen proposal. No extra budget,
old authorization, reserve transfer or automatic retry is permitted.

Only an explicitly identified `TransientHostIOError` can be manually retried:
one identical OP and one identical AC, at most two total, at most one per case,
and a linked new run_id with the same input hash. The identity, netlist, model,
temperature, excitation and criteria cannot change. Generic parser errors,
missing exports, syntax failures, timeouts and model excursions are not
automatically reclassified as retryable. Successful retry does not erase the
original receipt. All other invalidity/identity/coordinate/grid/model errors
stop. A measured functional miss alone can be a valid development negative.

`development_execution_status=subset_complete` means only all scheduled
development exports/validity checks completed. Benchmark `coverage_status`
remains partial; no full exact violation or independent witness is produced.
`intentionally_not_scheduled_corners` and `scheduled_missing_analyses` are
separate. Accounting/recovery cannot turn the four corners into a full 15-corner
evaluation. `development_status()` reports the combined four-corner schedule;
`evaluate_development()` reports each design separately.

## Comparator scope and strategy identity

`compare_for_search` is pair dispatch, **not** a uniform/transitive total order
over mixed Full/Hierarchical results. Regression example: Full A and C have
equal exact sum=1; their ordered vectors choose A<C. Their partial progress
values are 0 and 2; Hierarchical B has progress=1. The fallback gives C<B<A,
forming A<C<B<A. This synthetic counterexample proves a policy limitation;
it is not evidence that a historical optimization decision changed.

Adapter/checkpoint version `task9_9_structured_de_mode_bound_a1_v2` binds one
feedback mode. Default `rand1bin` uses Hierarchical feedback and rejects Full
before population mutation; restore also checks binding. A wholly Hierarchical
cohort uses the existing Partial comparator. Explicit Full mode still has
heuristic fallback for invalid/partial Full results; it is **not** asserted to
solve general incomplete/mixed feedback ordering. Old v1 checkpoints are
rejected rather than silently interpreted under a different policy. Historical
DE, objectives, comparators and experiments are unchanged; no search was run.

## Next approval and real-environment unknowns

There is no approved real authorization record. A future record must explicitly
bind the new candidate and the exact original development plan, backend=real,
approval ID/reference and executable hash, and be committed before launch.
The proposal's `awaiting_user_approval` field remains unchanged. Backend and
ledger must use the same independent authorization. Even direct real-backend
start refuses absent authorization and verifies executable bytes without a
version process. Config/model include checks precede real launch.

Fake tests establish control/accounting behavior only. Real ngspice syntax,
actual vectors/PFET coordinates and native export precision/grid, raw E2E
parsing, true OS termination/interrupt observations, and crash/power-loss
durability still require the separately approved bounded development test.
No production/reliability or independent-feasibility conclusion follows.
