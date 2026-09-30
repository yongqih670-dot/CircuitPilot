# Task 9.7 Phase-B revision 2 — preflight stop report

**Status: stopped at the charged preflight gate; no further simulation authorized by this run.** The approved plan remains byte-identical, SHA-256 `16f800e9a910078418ccbf0012a6837e3bb606110b6d13abad7dbf2c12a1ba22`. Protocol commit: `d170705ae034076bad8c817f513b516e92044310`; authorization and versioned-runner commit: `6b3146e52d46189e89225db757aa67455460d249`. Neither commit was pushed to GitHub during this task.

## Actual execution

The first six preflight starts were independent 7/0.6 µm single-device OP cases (NFET/PFET across all five process corners and three supply/temperature conditions). Their named internal vectors, external/oriented coordinates, applied supply/temperature, resolved source-sensor current, and forward model-voltage checks passed. This is **metering/fixture evidence only**, not OTA-role sufficiency or a seven-device v2 classification. Their measured model Id values, in charged launch order, were approximately `4.557451e−4`, `3.689792e−5`, `6.054650e−4`, `2.795065e−5`, `4.375773e−4`, and `6.546487e−6 A`; the individual raw/parsed records retain exact signs, units, model quantities, nodes and hashes.

Start 7 was the `tt__nominal` NFET current-splitter branch. Ngspice returned process exit code 0 and emitted `device_op.dat`, but its log reports `PPerror: syntax error in line segment` for the OP `wrdata` vector line near `v(gt) v(s1)`. The required `op.dat` was not produced, so external node/sensor data and KCL could not be parsed. The precise lexer cause (the `gt` node token is a plausible collision) has **not** been confirmed by another simulator run. The failure is a netlist-output/preflight failure, not evidence of circuit physical failure. The runner stopped before start 8 (diode/mirror); no result was promoted from the incomplete branch case.

| Activity | Completed/attempted | Status |
|---|---:|---|
| Charged preflight | 6 passed single-device; 1 failed branch; 1 unrun | Gate failed, 7/8 starts used |
| Independent calibration | 0/60 strata | Not started |
| Independent branch matrix | 0/30 | Not started |
| Sealed holdout | 0/180 | Unopened; no rule/no-rule freeze made |
| Known best fresh seven-device OP | 0/15 corners | Unopened |
| Independent fresh performance | 0/45 analyses | Not started |

The append-only ledger records **7** process starts, **4.108 s** accumulated simulator time, no orphans, no retries, and no activity/global overrun. One preflight start remains but cannot complete both the failed splitter measurement and the unrun mirror check. The 90 processes outside the 1010 allocated total remain unauthorized and unused. The six successful cases and failed case retain their raw netlists/logs/outputs under `research_runs/task9_7_phase_b_revision_2/cases/`; `environment.json` records executable/PDK fragment hashes; `ledger.jsonl`, `run_status.json` and `evidence_manifest.json` record accounting and file hashes. At stop, the manifest listed 38 raw/derived files totaling 47,746 bytes. Ledger SHA-256: `2b7b9d1289e158472d5982e07602f837cd50a6e6e2dca0f7db7a0faaf37da5d2`; failed-branch log SHA-256: `45ac2fdf87192af5ad24fb9c8e32fe5ff22bb68eb365286b80ca7b2130df2f94`.

A byte-preserving, CRC-tested ZIP of the stopped run (including the raw netlists, logs, six OP/device results, failed-branch partial result, environment, ledger and hash manifest) is `evidence/preflight_stop_7starts.zip`, 29,819 bytes, SHA-256 `d8c5c5a6a3a153d9cd4444bc8cee324265cca0d80c7b981edd063803f57731f1`. It is a copy; the original raw directory remains in place.

## Separate result categories and decision

- **Frozen v2:** unchanged, but no new best-design OP or Full classification was obtained in this run. The historical Task 9.6 v2 failure remains historical; it is not rewritten or counted as fresh Task 9.7 evidence.
- **Device diagnosis / candidate rule:** six independent metering checks passed. Calibration, branch KCL, holdout, and known-best device-state diagnosis are incomplete. No candidate H1 or no-rule state was frozen; there is no counterfactual OTA classification.
- **Measured performance:** the required fresh 45-analysis retest was not run. No new AC/transient or performance-pass claim is made.
- **Recommendation C:** evidence is insufficient because the preflight fixture failed. This is not proof that v2 is physically correct, not proof of an empty feasible region, and not a v3 proposal. Task 10 stays closed.

**Approval needed before any further simulation:** a reviewed, versioned syntax-only correction of the branch output expression/template (without changing D/G/S/B topology, bias, criteria or sample grid), plus explicit revised preflight accounting. Seven of eight approved preflight starts have already been consumed; a corrected splitter and the untouched mirror require at least two additional charged starts, so the original eight-start allocation is insufficient. Do not spend the 90 unallocated global slack, reinterpret a changed netlist as an identical retry, edit the frozen plan in place, or proceed to calibration without a new explicit approval. A hardened log-error gate should accompany the reviewed runner correction because ngspice returned exit code 0 despite the `wrdata` error.
