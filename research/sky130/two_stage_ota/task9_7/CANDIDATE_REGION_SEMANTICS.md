# Candidate operating-region semantics — not v3 adoption

Phase-A status: **incomplete research hypotheses, no executable v3 pass
rule or benchmark hash**. No existing candidate may be relabeled. The
approved scorer remains `model_consistent_saturation_v2`, hash
`8f622a92370e33ea6f608d7a31077096b8188b868dc070cebbf3ce67f9059708`.
Even if a later counterfactual proposal passes a design that failed v2,
the historical v2 failure remains a failure.

## Reference H0 and exploratory H1

H0 is the exact v2 rule for **each of all seven roles**: finite model
`vgs`, `vds`, `vth`, `vdsat`, `gm`, `gds`; type-normalized model
`vgs>vth`; `gm>0`, `gds>=0`, `vds>=0`, `vdsat>=0`, and
`vds+1e-6 V>=vdsat`. The `1e-6 V` tolerance is numerical equality only.
All seven must pass, and all frozen circuit performance constraints must
pass at all 15 corners. No semantic change is authorized.

H1 is a **conditional** replacement of H0's sharp on test, *not* a
current-only shortcut. Its necessary checks, applied independently to
the same seven roles and all 15 corners, would be:

1. Complete, finite, correctly oriented external signed terminal
   voltages and model-internal quantities; check the official SKY130
   model-valid VGS/VDS/VBS range separately. An out-of-range result is
   `OUT_OF_MODEL_RANGE`, not a physical positive. Negative oriented VDS
   is `REVERSE`, even if `abs(Id)>0`. PFET external VGS/VDS retain their
   negative signs; no `abs(VDS)` rescue is allowed.
2. The same model saturation test `vds+1e-6 V>=vdsat` with nonnegative
   internal VDS/VDSAT. This is a threshold in **volts** supplied by the
   model plus a numerical equality tolerance, not a new physical reserve.
   `gds` must be finite and nonnegative; `gm` must be finite and positive.
3. A resolved, oriented and branch-consistent current: `|Id|>I_num`
   (amperes), where `I_num` is calculated from configured ngspice ABSTOL
   and independent calibration null-sensor residuals exactly as specified
   in `PHYSICS_CALIBRATION_PROTOCOL.md`. `I_num` is only the **numerical
   validity** floor. Sensor direction and KCL tolerance are separately
   verified; internal model Id is never silently equated to external
   branch current. `gm/abs(Id)` has unit `1/V`, is reported only above
   that floor, and is an inversion diagnostic, not a pass threshold.
4. A **role-specific physical adequacy condition** justified without
   inspecting the known Task 9.6 best/baseline/neighbor outcomes and
   frozen before holdout. This condition is presently **undefined**.
   Neither `|Id|>I_num`, `gm>0`, `gm/Id` alone nor performance success
   fills this gap. Thus H1 cannot currently return `PASS` or be hashed
   as an adopted benchmark. In Phase B, failure to derive defensible
   role thresholds ends in Decision C (or B if evidence favors H0),
   without opening holdout merely to find a convenient cutoff.

| OTA role(s) | Required physical question beyond generic checks | Current threshold status |
| --- | --- | --- |
| `input_minus`, `input_plus` (NFET) | Does a balanced pair provide adequate differential transconductance/steering, with sensed sum consistent with tail branch? | No independently justified minimum `gm` (S), current (A), charge/inversion or `gm/Id` (1/V) target yet. |
| `load_mirror`, `load_first` (PFET) | Does diode/mirror path conduct and mirror with tolerable branch mismatch and compliance? | No independent ratio tolerance or minimum branch current (A) yet. `VGS<=VTH` is not proof of zero mirror current. |
| `tail` (NFET) | Is the sensed tail current sufficient and consistent with both input paths without losing headroom? | No independent current/headroom reserve beyond model saturation yet. |
| `second_stage` (NFET), `second_load` (PFET) | Can output path source/sink the frozen load and transient slew without branch imbalance? | Frozen circuit slew/power remain hard constraints; no independently justified static per-device current (A) or margin (V) threshold yet. |

The frozen output load and minimum slew imply a dimensional diagnostic
`C_L*Slew_min = (1 pF)*(0.5 MV/s) = 0.5 µA`, but the Miller capacitor,
input-current steering, bias sharing and parasitics prevent equating this
to **every** device's OP Id. It is not used as a hard threshold or fitted
to the best candidate. A role-specific rule would need independent branch
measurements plus a justified circuit relationship and uncertainty
tolerance; the isolated-device grid alone may be insufficient. Published
PDK threshold/valid-voltage tables and BSIM4 outputs are not specifications
for minimum OTA inversion degree.

## Missing data, error tolerance and decision boundary

All required external/model/branch evidence must carry units, sign,
source, process/temperature and validity flags. Missing/nonfinite Id,
gm, gds, VTH, VDSAT, node, current-sensor or KCL evidence gives
`UNKNOWN`/invalid, not `PASS`; an errored process consumes budget.
`gm/Id` is `null` at or below `I_num`. Numerical voltage equality uses
the unchanged `1e-6 V` v2 allowance. Branch KCL uses configured
`ABSTOL + RELTOL*max(|sensed branch currents|)` in amperes as an
instrument-consistency tolerance, **not** a design current threshold.
Any larger physical margin or role-specific tolerance must have a
separate independently justified value, version, unit and pre-holdout
freeze; otherwise no H1 classification is permitted. The rule is not
applicable to reverse-bias controls, out-of-model-range probes,
unverified wrapper current mappings, other transistor families, other
topologies, or post-layout/silicon claims.

If a complete new rule is eventually frozen and validated, report its
counterfactual classifications **separately** from v2 and separately
from the measured OP/AC/transient performance. A formal v3 adoption,
benchmark-hash change, search or Task 10 gate requires later explicit
authorization and its own evidence; none occurs in Task 9.7 Phase A.
