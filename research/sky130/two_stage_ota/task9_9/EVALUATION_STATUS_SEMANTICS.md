# Orthogonal result dimensions v1

Each candidate and corner has independent `evaluation_status`, `coverage_status`, and `feasibility_status` fields. Stage records additionally retain process and measurement status. Allowed evaluation states are `valid`, `model_invalid`, `simulation_error`, `measurement_invalid`, `missing_evidence`; coverage states are `complete`, `partial`, `budget_terminated`; feasibility states are `feasible`, `measured_infeasible`, `undetermined`. The stage parser stops at its first blocking check and records that rule; subsequent checks remain unverified. Across attempted stages the summary precedence is simulation error, measurement invalid, model invalid, missing evidence, valid, with every stage's recorded reason and raw evidence preserved. Precedence does not erase the cost ledger.

| Evidence | Evaluation | Coverage | Feasibility |
|---|---|---|---|
| All 45 required stage records are valid and all hard tests pass | valid | complete | feasible |
| Complete valid Full with a hard failure | valid | complete | measured_infeasible |
| Valid early hard failure at a measured stage | valid | partial | measured_infeasible |
| Budget stops before either a positive matrix or a measured failure | valid | budget_terminated | undetermined |
| A measured model-domain excursion, regardless of apparent performance | model_invalid | complete or partial | undetermined |
| Required export is absent from an attempted stage | missing_evidence | complete or partial | undetermined |

`complete` means all three required stage attempts/evidence records are present at all 15 corners; it does not imply successful parsing or valid physics. An invalid complete matrix cannot produce an exact violation or positive witness. Unstarted stages of an intentional hierarchy/budget stop are coverage unknowns, not fabricated missing-file failures. A claimed `finished` Full with missing stages is `missing_evidence`. All 15 corner IDs are always emitted, including unstarted corners. A positive complete Hierarchical result is feasible evidence but has no independent Full exact certificate.

Stage acceptance is fail-closed through the named YAML checklist. Exit code zero does not override an error anywhere in the log. Required outputs must be nonempty, have exact columns and finite values, match registered content hashes and the same unique run ID; sealed derived measurements must match their artifact. Configuration, all twelve bounds (including preserved four-ULP endpoint canonicalization), frozen PDK/model and corner identity, actual VDD (1 nV tolerance), actual reported temperature (1e−9 °C tolerance), and complete trace/AC shape are checked. There is no universal VGS/VTH hard gate and no silent missing-value penalty pretending to be physics.

Valid-stage observed failures can remain in partial feedback even if another stage later makes the entire result invalid. They are local observed evidence, not a final physical infeasibility label for that invalid candidate. Their lower bound is conditional on valid model evidence; invalid stages contribute no component. Only the candidate evaluator declares final status.

The candidate identity is not a final experimental benchmark hash. Therefore `witness_eligible=false` for every Phase-A output, including an artificial perfect synthetic matrix. A later formally frozen version and guard must additionally verify real source provenance, `future_witness_full` tier, explicit freeze approval, complete valid Full/15/45 evidence, and disjoint discovery lineage. A development record cannot self-promote by changing a Boolean.

Statistics report all attempted evaluation candidates, valid candidates, each invalid category (including missing evidence), partial, budget-terminated, complete and feasible counts together with total process/time costs. Primary success-rate denominator is **all attempted candidates in the named cohort**. The valid-only rate may be supplementary and labeled; never hide invalid attempts. Fixture calibration, development, search discovery, witness remeasurement and formal optimizer cohorts have separate denominators. Retries keep their original candidate/run lineage, add charged process/analysis attempts, and never become independent draws.
