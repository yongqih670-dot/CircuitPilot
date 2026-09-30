# Task 9.7 execution plan — Phase A freeze, Phase B NOT approved

This plan is preregistration, not authorization to run ngspice. The companion
`execution_plan.json` has schema
`task9_7_phase_a_preregistered_execution_plan_v1`, SHA-256
`671eab40f935e7711554d364403c74d46fc4bb147d09594b149a72eef761dcd9`,
and `phase_b_approved=false`. Phase A used **zero** Task 9.7 simulator
processes. A separate user approval tied to this exact file/hash is required
before Phase B. No infinite search, v2 change, formal v3 or Task 10 run is
authorized.

## Immutable identity and separation

Parent commit: `c4fc822c08b8fddea06ce6add75848529f9e97b8`.
Benchmark v2 hash:
`8f622a92370e33ea6f608d7a31077096b8188b868dc070cebbf3ce67f9059708`.
Use the same locked SKY130A PDK/model files, seven-device OTA topology,
12-variable/global-bound definition, 15 named corners, selected performance
thresholds and original OP/AC/transient semantics. Do not edit or
re-score Tasks 6–9.6. Archive new data only under a Task 9.7 run root.
Historical best `promotion_07` and old baseline are known diagnostics,
not calibration or validation. Its Full matrix was negative under v2;
its prior performance success is a historical observation, not a fresh
Task 9.7 verification. Baseline Id may **never** fill in best-design Id.

## Bounded, charged Phase-B activities

| Activity | Exact maximum ngspice starts |
| --- | ---: |
| Meter/coordinate/parser and sensor-equivalence preflight | 8 |
| Independent NFET/PFET calibration: 2 types x 15 P/T x 2 geometries x 12 bias cells | 720 |
| Sealed holdout: 2 types x 15 P/T x 1 new geometry x 6 bias cells | 180 |
| Independent current-splitter/mirror branch controls: 2 x 15 P/T | 30 |
| Known best design, fresh instrumented OP with **all seven Id** at all 15 corners | 15 |
| If performance must be reconfirmed, one independent uninstrumented 15 x (OP+AC+transient) Full matrix | 45 |
| Failed starts and separately logged retries, including validation | 72 |
| **Allocated maximum** | **1,070** |

Hard ceilings are **1,100 starts**, **3,600 accumulated simulator seconds**,
**21,600 wall seconds (six hours)** from the first Phase-B start, and
**30 seconds per process**. The 30-start difference between allocated
and global cap is *not spendable* without new approval. Every probe,
failed start, attempted retry, full matrix and validation costs against
both its activity allocation and global ceilings. Charge elapsed time
even on error, conservatively charge orphaned starts at reserved timeout,
persist each start/finish with fsync, and fail closed on ledger corruption.
One retry per failed cell may use the 72-process reserve if capacity remains;
it does not overwrite the first attempt. No automatic added budget.
Seeds `97011`, `97012`, `97013` randomize run **order only** for the fixed
calibration, holdout and branch lists; they may not change sample selection.

## Gate and run order after separate approval

1. Confirm the separate approval and frozen plan hash; implement a new
   versioned Task 9.7 ledger/runner without modifying historical runners.
   Run no-simulator tests for charge/recovery, configured tolerance capture,
   PDK hash/corner, two voltage coordinate systems, PFET sign, model-vector
   parsing, missing/nonfinite behavior, current-sensor direction, branch KCL
   residual and raw-file hashing. Start a maximum of eight budgeted
   preflight OP processes only after these tests. Verify that adding
   zero-volt current sensors does not change an OTA OP beyond configured
   numerical tolerance and that all three standalone geometries resolve
   legal model bins. Failure stops; no unapproved geometry/threshold swap.
2. Acquire the **fresh** 15-corner all-seven-device instrumented OP record
   for the known Task 9.6 best design. Verify process completion and raw
   archive integrity, but seal its parsed device results and do not inspect
   or use them to select a physical threshold before the candidate/no-rule
   freeze. The old baseline's Id is not a substitute. This is a diagnostic
   case, not a calibration or holdout sample.
3. Run the 720 fixed calibration OP cells and 30 independent branch OP
   controls. Each standalone probe includes a separate zero-volt external
   drain-current sensor, so internal Id is cross-checked rather than assumed
   equal. Validate all 15 real process/temperature combinations, model
   validity, null/reverse controls and required near-threshold/headroom
   coverage specified in `PHYSICS_CALIBRATION_PROTOCOL.md`. Missing
   coverage or unreliable sensors precludes a candidate rule and is
   recorded as an explicit limitation; no adaptive grid extension.
4. Derive the **numerical** `I_num` from configured ABSTOL and calibration
   null-sensor residuals. If an independently physically justified
   role-level adequacy criterion can be specified, write its exact rule,
   thresholds/units/error tolerances, missing-data behavior, tests and
   hashes to a candidate freeze record. This must happen before opening
   holdout. The known OTA cases cannot choose or tune the thresholds.
   If such a rule cannot be justified, freeze that *no-rule* status and
   do not spend the holdout as a threshold-discovery set.
5. After the rule/no-rule freeze, open the sealed known-best OP only as a
   diagnostic and report model Id, signed external branch currents, gm,
   gds, VTH/VDSAT, saturation/inversion diagnostics and relevant nodes at
   all 15 corners. Do not feed this result back into threshold selection.
   If no rule was frozen, stop the validation path here and report C or B.
6. Only if a concrete rule was frozen before opening the known-best OP, run/open
   the 180 fixed holdout OP cells and evaluate it **once**. A holdout
   failure is failure of that proposal, not permission to retune and
   reuse the same set as holdout. No data-dependent extra samples are added.
7. If claiming newly confirmed performance, run the separate complete
   **45-analysis Full** matrix. A 15-OP diagnostic alone cannot reconfirm
   AC or transient. If budget
   runs out before either mandatory best-OP or required 45-run matrix,
   mark that conclusion UNKNOWN; do not reuse historical Id or partial
   analyses as fresh evidence.
8. Archive all exact netlists, model/environment fingerprints, stdout/stderr
   logs, raw OP/AC/transient waveforms/measurements, sensor definitions,
   calibration/holdout split IDs, ledger, parser/rule/test hashes and a
   SHA-256 inventory with CRC/size checks. Report three separate columns:
   historical/fresh **v2 classification**, frozen-candidate
   **counterfactual classification**, and independently **measured
   performance**. Counterfactual positives are never v2 witnesses.

Stop new simulation immediately on process/time/wall ceiling, missing
model/coordinate proof or irrecoverable metering/archival error. Invalid
calibration coverage, absent independent physical threshold, failed
pre-holdout freeze or failed holdout ends the candidate-validation path;
open and report already-sealed known-case evidence only when its integrity
is verified. A finite negative search/probe set cannot prove an empty feasible
region. Permissible final recommendations are: A, an independently
validated **proposal** for a concrete v3 rule; B, retain v2 and separately
request bias/size diagnostics; or C, evidence insufficient with exact
missing experiments. Even A does not adopt v3: a separate benchmark freeze,
real Full positive witness, positive Hierarchical validation and
preregistered neighborhood check are required before asking to open Task 10.
