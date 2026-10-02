# Independent calibration / sealed holdout preparation

Status: proposal only. No final benchmark adoption/freeze, sample generation or execution is authorized here. Calibration means checking the measurement/classification chain, never fitting a physical threshold. The authoritative proposed numbers and ordering are in `calibration_holdout_plan.json`; behavior is enumerated by `execution_contract.json` and its versioned adapter.

## Fixed cases and observables

Retain the old proposal's 18 fixtures, 8 fresh OTA calibration and 4 sealed OTA holdout. The fixed fixtures are templates, not newly measured evidence or OTA samples. Twelve single-device fixtures are NFET/PFET × TT/27°C, SS/125°C, FF/−40°C × normal/reverse. Bind the previously under-specified fixture supply to the existing matching corner: TT=1.80 V, SS=1.62 V, FF=1.98 V. Normal signed D/G/S/B: NFET=(0.6,0.9,0,0) V; PFET=(VDD−0.6,VDD−0.9,VDD,VDD) V. Reverse changes only D to S−0.1 V (NFET) or S+0.1 V (PFET). Single-device W=2 µm, L=0.5 µm as the old proposal. Normal controls expect valid measurements; reverse controls expect documented signed-model-domain rejection, not an OTA physical negative. Labels originate from imposed port connections/domain definitions, not B1 outcomes.

Six branch fixtures retain Task 9.7's recovered `gtail` splitter and diode-connected PFET mirror, each at those three fixed P/T/supply combinations. W=7 µm, L=0.6 µm, splitter gate sources=0.9 V, both drain clamps=0.8 V; mirror reference sink=10 µA, output clamp=VDD−0.8 V. Their exact sources are byte-bound in the parent inventory. Export precision alone is `numdgt=17`. No electrical options, stimuli, models or connectivity change.

Each generated `.cir` and the fixture-specific parser show D/G/S/B and source directions. Splitter sensors VS1:s1→tail, VS2:s2→tail, VST:tail→td; KCL is −I(VS1)−I(VS2)+I(VST)=0. Mirror reference D/G connect via zero-volt sensors, so VGS=VDS, not independently adjustable. Mirror sensors and KCL: −I(VDRREF)+I(VGREF)+I(VGOUT)+I(VIR)=0; −I(VDR_OUT)+I(VOUTD)=0; I(VIR)−10 µA=0. Residual tolerance is n×1 pA + 0.001×Σ|I|, from the archived branch protocol. Diode D/G voltage equality tolerance 10 µV. Internal compact-model Id is not generally a sensor/whole-branch current (gate/bulk/leakage contributions); no hard Id=branch-current identity or mirror accuracy threshold is invented.

Export all relevant node voltages, sensor currents and each fixture's own 1/2/3 device vectors Id,VGS,VDS,VTH,VDSAT,gm,gds. Finite values, strict column names/cardinality, exact registered netlist, corner/model identity, whole-log error checks, recorded temperature, VDD and model-normalized coordinates precede classification. Coordinate tolerance is the unchanged 10 µV diagnostic/export check; this does not replace OTA saturation's unchanged 1 µV hard tolerance. Reverse-control internal source/drain-swapped coordinates are retained but expressly not interpreted as forward-domain evidence. Their signed external excitation/domain rejection remains testable; wrong external stimulus/identity/columns/NaN still globally fail. This fixture-specific exception never applies to OTA bias/trace checks.

Normal fixtures check model validity and sensors, not seven-role OTA gm/saturation/performance hard gates. gm/Id and voltage margins are diagnostic. Normal fixtures unexpectedly outside range or a reverse control not correctly rejected stop the suite. Negative-control success is only classification-check success.

## New OTA data, not generated in this task

Scrambled SciPy Sobol d=12; calibration seed=9909001, `random_base2(3)`=8; holdout seed=9909002, `random_base2(2)`=4. Pin Python/NumPy/SciPy versions and installed code hashes. Map through unchanged `task7_protocol.decode_unit_candidate` (log widths/Cc, linear lengths/bias), exact frozen 12-dimensional bounds. No conditioning on best/midpoint measurements, no seed replacement, no redraw for model invalidity or measured performance misses.

Generate after explicit final freeze and generation approval: calibration coordinates, then holdout coordinates, before any new simulation results. Establish a complete machine exclusion registry of recoverable Tasks 6–9 historical and Tasks 9.5–9.9 development parameter vectors. Include calibration vectors when checking holdout. Exact duplicates or unit-cube L∞ distance ≤0.02 to a registered vector (including generated siblings) quarantine the whole generation batch and stop: do not fill quotas. The radius is a conservative independence-check proposal, not a circuit threshold; user approval is required. If the registry cannot be demonstrated complete, do not assert independence or start generation. Generator tests use injected fake coordinates only, not the actual seeds' OTA outputs.

Machine separation: historical/development/future_validation data tier; development_sample; final_benchmark_hash; generation_protocol_version/hash; seed; parameters_hash; generated_after_freeze; partition; parent_sample_id. Independent samples have no parent. Candidate IDs and evaluation IDs bind one partition/parameter hash/purpose/mode. A retry has a new run_id, same evaluation_id and exact prepared inputs; it never supplies a new independent sample.

All 12 OTA cases are planned Full, canonical corner order TT nominal/low-hot/high-cold, then SS, FF, FS, SF in that order; within each corner OP→AC→transient. Full retains valid hard failures and completes all planned measurements unless another authorized stop triggers. Never convert it into Hierarchical retrospectively; stopped coverage is partial, exact violation unavailable. OTA geometry, model ranges, AC grid, native transient grid, stimuli and hard specifications stay unchanged.

## Holdout custody and invalidation

An independent user/custodian retains the encrypted holdout payload and key. Record ciphertext SHA-256, sampling/final-freeze identities and sealing time before any calibration measurement. The calibration runner must not receive the key or plaintext. A sealing/opening record also commits the plaintext hash when released. Opening needs separate stage execution approval, all 18 fixture checks passed, sufficient OTA calibration coverage, unchanged final identity/rules, reconciled costs and no global anomaly. The opening record binds the calibration report, session, final identity and the released sample file hash. Plaintext supplied before these gates invalidates independence; re-sealing does not restore it. Code/rule tuning after opening invalidates that holdout for the changed identity. Custody is an external prerequisite, not claimed as completed here.

## Sufficient valid coverage (new explicit acceptance proposal)

Fixtures: every one of the 18 expected checks must pass, including valid normal measurements and correctly rejected reverse controls; all-rejected is insufficient. OTA, separately for calibration and holdout: every planned step has a terminal attempt or linked candidate-level not_run; no unresolved global anomaly or fee; the union of valid OP/AC/transient measurements covers all 15×3 cells; at least one case completes all 45 model-valid measurements (whether measured feasible or measured infeasible). This validates Full collection/aggregation without requiring a positive witness or fitted positive/negative ratio. Other reliable model-invalid cases may remain rejected, counted in the entered-evaluation denominator. No guarantee that these random cases supply sufficient coverage. Insufficient coverage is reported as such; do not open holdout after insufficient calibration, redraw, retune, append budget or launch a scan.

This concretizes B2's representative-path gate and changes the old informal all-OTA-valid interpretation. It is a prospective acceptance proposal requiring approval, not a retrospective B1 pass. B1 remains stopped/readiness=false. No missing-output exception is a planned skip: every skip links the causal run_id and carries zero actual process cost.

## Independent budget recomputation / requested caps

| Cohort | Main processes | OP (includes AC OP) | AC | transient | Fixed reserve | Simulator seconds | Wall seconds |
|---|---:|---:|---:|---:|---|---:|---:|
| 18 fixtures | 18 | 18 | 0 | 0 | 1 OP | 180 | 900 |
| 8 OTA calibration × 15 corners | 360 | 240 | 120 | 120 | 1 AC (also 1 OP) | 2400 | 5400 |
| 4 sealed OTA holdout × 15 corners | 180 | 120 | 60 | 60 | 1 transient | 1020 | 3600 |
| Main total | **558** | **378** | **180** | **180** | 3 processes total | **3600** | **10800 global** |

558=18+12×15×3; OP=18+12×15×(standalone OP+AC bias OP). With all reserves: 561 processes, OP≤380, AC≤181, transient≤181. Cohort wall caps sum to 9900 s, with the global cap 10800 s also enforced; no unused stage reservation transfers. These are finite conservative engineering caps, not runtime predictions from B1. At 30 s/process they do not guarantee completion: cumulative or wall exhaustion produces honest partial/insufficient coverage. All failures, explicit retries and confirmed cleanup time are charged; 30 s is never assumed to bound an unknown hard-exit runtime. Reserve 30 s before each launch; actual overrun remains recorded and stops further execution. New session wall begins at its creation and includes manual waiting; each cohort wall begins at its first durable reservation. No automatic extension/reset.

Maximum retries 3, at most 1 identical retry per case, automatic=0; only confirmed temporary host-I/O failures with evidence and a new run-specific user approval. Timeout, syntax, parser, model, coordinate, identity and grid failures cannot use reserves. Proposal repartitions the old calibration/holdout group reserve of one OP/AC/transient into these named nontransferable stage slots. No old B1 balance or authorization, and none of the old 7140-process umbrella is available.

## Preserved later gates / old-to-new mapping

| Old plan gate | This package | Remaining authorization |
|---|---|---|
| 18 fixtures + 8 fresh calibration | Same scale; explicit wiring/coverage/control/budget above | Final definition+identity, generation and calibration execution |
| 4 sealed holdout | Preserved; opening only after calibration coverage | Separate opening/execution and custody proof |
| Independent discovery: 2 restarts, 128 DE trials | Preserved, **not implemented/launched by this adapter** | Separate protocol/budget approval after calibration+holdout |
| Fresh Full witness: 15 corners/45 analyses | Preserved; development best never substitutes | Separate execution approval |
| Positive Hierarchical witness | Preserved, bound mode/order; no mixed-mode full-order claim | Separate execution approval |
| Six neighbours, paired Full/Hierarchical | Preserved: 3 paired ±0.02 unit directions, seed 9909201, reflection, no redraw | Separate approved neighbourhood plan/budget |
| Naturally available boundary paired checks | Preserved, up to two naturally discovered cases; if absent explicitly report unavailable | Separate approval; not forced boundary search |
| Task 10 | BLOCKED, tied to the final user-approved frozen benchmark | Explicit later Task 10 approval after all applicable gates |

No later gate is deleted or substituted. The current performance-oriented v3 physical definition is only a candidate direction; user chooses the final benchmark. A positive calibration sample, if observed, is not discovery, fresh witness verification, neighbourhood validation, or formal algorithm evaluation.
