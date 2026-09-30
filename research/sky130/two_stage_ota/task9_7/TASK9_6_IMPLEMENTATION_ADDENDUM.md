# Task 9.6 implementation addendum (Task 9.7 Phase A)

Status: read-only historical audit, 2026-09-30. This addendum does **not**
change a Task 9.6 file, candidate, matrix, process ledger, benchmark hash or
Decision B. Benchmark v2 remains `8f622a92370e33ea6f608d7a31077096b8188b868dc070cebbf3ce67f9059708`.
The preserved inputs are `scripts/task9_6_run_phase_b.py` (SHA-256
`d4f3bfb44731cab2e35d13a98ed7271cf0b17460a22aefec7a7409c275a00428`),
`task9_6/search_candidate_index.json.gz` (SHA-256
`9e5ca6fa73ad9c437fbbeffc38c3df911810349c435745b1fe251bd55ab9a07e`)
and `task9_6/phase_b_results.json` (SHA-256
`81c2c8a3974864abe7ec9002b4d4703bc67f9da1e6078a748e67941661344291`).

## Reproduced discrepancies

1. **DE feedback ordering.** `PARTIAL_SEARCH_SCORE.md` preregistered the
   lexicographic key `(-passed_stages, -passed_corners, lower_bound,
   device_margin_penalty, parameter_hash)`. Promotion in `_promote` uses this
   exact key. But `_de_scalar` passed to `DifferentialEvolutionOptimizer.tell`
   is `-10000*stages - 100*corners + (2/pi)*atan(lower_bound) +
   0.01*(2/pi)*atan(penalty)`. Bounding the last two terms preserves the
   coarse stage/corner priority but **does not** preserve the lower-bound-first
   order when a small lower-bound difference competes with a penalty
   difference; it also omits the hash tie-breaker. Among 64 saved DE rows,
   six unordered pairs reverse the preregistered ordering. For IDs 3 and 20,
   both keys start `(0,0)`; ID 3 has lower bound `1.0580520294117648` and
   penalty `72.699252847`, while ID 20 has lower bound
   `1.0581811294117647` and penalty `30.529825127`. The tuple prefers 3;
   the scalar scores `0.5278649821117036` and `0.5277828710497396`, so
   the scalar prefers 20. A pairwise reversal alone does not establish that
   those two candidates were ever compared by the optimizer.
2. **Common-prefix target selection.** The configured DE population has
   eight entries; `tell` replaces target slot `(candidate_id-8) mod 8` when
   the trial score is no worse. Replaying the saved *actual* feedback from
   initialization up to the first divergence reproduces the comparison at
   candidate 13 against target candidate 5. Trial 13's tuple has lower
   bound `1.9029092442` and penalty `6.868188222`; target 5 has
   `1.9030512096` and `5.726517366`. The preregistered tuple accepts
   trial 13; historical scalar `0.7010526001454793` versus target
   `0.7008919927370719` rejects it. This establishes a changed
   **target-replacement decision for the recorded common prefix**, not the
   final counterfactual search outcome. Because `best1bin` is adaptive,
   candidate 14 onward might have been different; no full corrected-search
   replay or new simulation has been performed. Historical eight
   method-blind promotions still used the exact tuple on the *candidates
   actually generated*, and all historical Full-v2 results remain valid
   measurements of those candidates.
3. **The named `local_trust_region` was fixed-anchor sampling.**
   `_local_proposals` computes one anchor from the best five-corner
   sensitivity candidate, uses seed `96002`, and precomputes 32 distinct
   proposals. Each changes exactly two focus coordinates by a choice from
   `{-0.08,-0.04,-0.02,+0.02,+0.04,+0.08}` in frozen normalized coordinates,
   using an inward sign flip at a boundary. It never updates the anchor,
   radius, or acceptance policy from the 32 measured results. The new
   no-simulator test confirms determinism and exactly two coordinates
   differing from that single anchor. It is *fixed-anchor local
   perturbation*, not an adaptive trust-region method. Its budget, measured
   outcomes and labels in the immutable ledger are not altered here.
4. **Sensitivity report arithmetic wording.** The first sentence of
   `LOCAL_ROBUST_SENSITIVITY_REPORT.md` says `48 ... x five ... x 20 ngspice
   processes = 960`. The `20` is **per candidate**, not per corner:
   `48 candidates x [5 corners x (OP+AC+transient+diagnostic OP)] =
   48 x (5 x 4) = 960` starts. Equivalently, 240 candidate-corner groups
   each contain four processes. The 960 ledger entries, 1,680 device-corner
   rows and published budget are not disputed; only the written factorization
   is wrong. The historical report is left byte-identical.

## Reproduction and future reuse boundary

`C:/Anaconda/python.exe -m scripts.task9_7_replay_feedback` reads only the
saved compressed index and historical scalar function. Its output includes
the six reversal pairs and first common-prefix target decision. Run
`C:/Anaconda/python.exe -m pytest -q tests/test_task9_7_replay_feedback.py`
for no-simulator checks. The replay deliberately stops at first divergence;
feeding the rest of the *old* proposal sequence to a counterfactual optimizer
would not be a faithful adaptive replay.

If a future task reuses DE, implement a new, separately named
`task9_7_de_lexicographic_feedback_v1` with tuple-valued fitness and an
explicit total comparator including the parameter-hash tie-breaker. Version
the optimizer checkpoint schema and prohibit loading old scalar checkpoints
as tuple checkpoints. Unit tests must cover the recorded IDs 3/20 and
13/5, equal-lower-bound penalty/hash ties, invalid/missing feedback,
population replacement and deterministic restart. An integration test must
replay `ask/tell` until the first divergent decision and then regenerate
the later proposals under the new policy; it must **not** claim the old
later proposals are the new trajectory. For the local arm, either rename
it `fixed_anchor_two_coordinate_v1` without changing generation, or propose
a separately versioned adaptive trust-region algorithm with its own frozen
update/radius rule, seed, budget and tests. Neither correction is implemented
or retroactively applied in Phase A.
