# Task 9.9 Phase B — B0 lifecycle repair and B1 readiness

This is a successor **implementation candidate**, not a final experimental
benchmark freeze or v3 adoption. The current direct user instruction authorizes
the specific B0 repair and the unchanged bounded B1 development test **only
after every B0 test passes and repair/identity/authorization are committed**.
No formal calibration, search, witness, validation, Task 10 or GitHub push.

## Narrow lifecycle change

Runner version: `task9_9_development_runner_phase_b_v2`; ledger schema v2. Spawn
handle assignment, PID persistence and waiting share a single exception guard.
After obtaining a process handle, all capturable exceptions/cancellation attempt
terminate → wait(1 s) → if necessary kill → wait(1 s). Cleanup does not depend
on any ledger write succeeding, and catches/records its own failures or a second
interrupt. The original exception/traceback remains primary and is re-raised;
timeout retains its original cause and the cleanup record. Confirmed cleanup
records elapsed wall time including termination overhead, once. A later audit
write cannot change that receipt. No clipping to 30 seconds; an overrun is an
honest charged deviation and stop.

`lifecycle_exception.json` and append-only lifecycle events retain the original
exception, bounded cleanup actions, exact-fee reconciliation status and secondary
storage errors. If ledger writes fail permanently, cleanup still runs, the
durable pre-start reservation blocks subsequent starts, and a local sidecar
records the observed facts where possible. A secondary cleanup/storage error
must not mask the primary exception.

## Uncertainty and recovery limits

Unconfirmed exit keeps state `unresolved`, full reservation, fee uncertainty
and a stop. Known elapsed-so-far is labeled a host observation, not final runtime.
Unknown recovery time is **not** replaced with 30 seconds. Thirty seconds is
only a budget allocation hold; after a hard parent exit it is not a measured
fee or proven runtime upper bound. Known charged seconds are a subtotal when
any attempt is unresolved; `budget_verified=false`, and no scoring or new
process may proceed. An independently established later duration, including a
duration >30 seconds, is recorded honestly without rewriting prior events.

There is no generic OS scheduler/recovery service. SIGKILL, power loss or parent
hard exit cannot run Python cleanup. A cancellation inside process creation
before a handle returns cannot uniquely identify/terminate a possible child;
the start outcome and fee remain uncertain, reservations are retained, and no
duplicate start is authorized. Missing output or a reusable PID alone is not
proof of termination or elapsed time. External host evidence and explicit review
are required; this task does not add a general recovery platform.

## B0 test and history identity

Two independent XML suites rerun the **194 prior cases** and the **26 new B0
cases**. A session-wide no-real-process guard records candidate hash and zero
ngspice starts in both XML suites. B1 authorization creation rejects failing,
skipped, incomplete or stale/unbound results. One obsolete A.1 assertion that
treated an unknown duration as 30 s is updated to test uncertainty/stop behavior;
the original A.1 XML/report/identity remain untouched. Tests cover interrupts,
PID/ledger failures, permanent storage failures, terminate/wait/kill failures,
confirmed fee reconciliation once, no-handle cancellation, uncertainty after
hard exits, and per-attempt retry approval/path/order checks without real launch.

Parent candidate:
`1cab0f37d40fbcdbfa4c4ccb6ce7d3ce433843afe5989378f6ceea54930dbff9`.
Parent commit: `97af952a17b397982b944d7c1ccacda4ef3a9303`.
Tasks 6–9.8 and historical code are checked against the original 1369-file byte
lock; all 32 original Task 9.9 A/A.1 records receive an additional byte lock.
Requirements, exact fitness, topology, dimensions/bounds, stimuli, 15 PVT corners,
device/model rules and their tolerances are unchanged. Source/validity identity
changes describe only this lifecycle/accounting/explicit execution control.

## B1 authorization and execution

`development_authorization.json` is a new independent record referencing this
user instruction, B0 test evidence, successor candidate, runner, original plan,
executable and model environment hashes. The original proposal remains
`awaiting_user_approval`; its frozen bytes are never rewritten. Candidate fields
do not self-authorize; development permission comes only from the independent
record. The record and all repair/test/identity files must be locally committed
before the first process. No GitHub upload is authorized.

One fixed ledger: `phase_b/development_ledger.sqlite3`; one output root:
`phase_b/runs`. Real authorization enforces both and refuses a reset ledger.
Only the controlled runner launches ngspice. The file-hash environment check and
ASCII cache copies use identical model bytes and no simulator/version process.
Execution is serial, with each step parsed, validated and charged before next:

1. Task 9.7 development best, TT nominal: OP → AC → transient.
2. Same best, FF high-V/low-T: OP → AC → transient.
3. Frozen physical midpoint, TT nominal: OP → AC → transient.
4. Same midpoint, FF high-V/low-T: OP → AC → transient.

The first OP is primary attempt 1/12, not an extra smoke process. AC's additional
explicit OP is charged. Original limits remain: primary 12; max processes 14;
OP≤10, AC≤5, transient≤4; cumulative simulator time≤420 s; wall≤1800 s;
timeout 30 s; retries≤2; automatic retries=0; reserves nontransferable. Reserved
host-I/O retries require evidence and a **new explicit user approval for that
specific run**, not merely a retry flag. No retries are approved by this record.

Any unexpected identity/coordinate/parser/model/grid/execution error immediately
stops and archives what actually ran. No onsite code fix/re-run is authorized.
Valid measured performance misses are permitted development negatives, not
permission to tune a design. This four-corner suite cannot produce Full 15/15,
exact full robust violation, an independent witness or Task 10 readiness.

The execution script is one session, not a continuation/search command: after
recorded attempts, reinvocation reports existing data instead of launching new
processes. Per-design benchmark candidate status, process/measurement status,
cost validity and development completion are reported separately. Raw netlists,
logs, data, model copies, parsed/evaluated artifacts, database/export, authorization,
environment and hashes are preserved. Real environment behavior is tested only
in the authorized B1 steps; B0 mocks do not pre-prove E2E readiness.
