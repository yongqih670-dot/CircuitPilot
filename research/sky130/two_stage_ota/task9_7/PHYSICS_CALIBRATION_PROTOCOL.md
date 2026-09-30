# Independent physics calibration protocol (Task 9.7 Phase A)

Status: preregistered design only; **zero Task 9.7 ngspice processes run**.
The executable budget, exact grids, seeds and stop rules are in
`execution_plan.json`. The controls and geometries below were chosen from
device operating ranges and the frozen global geometry envelope, not from
the Task 9.6 best design's measured VGS, VTH, Id or gm. The known Task 9.6
best complete design (`promotion_07`, parameter hash
`e718434a0b50bd9c1a0542bf3a43b071a677d50fc9a4613682e466999005fa14`)
and the old 12/15 baseline are *diagnostic cases*, never independent
calibration or holdout samples. Their result-tuned neighbors are excluded.

## Standalone probes and blinded split

Use the locked `sky130_fd_pr__nfet_01v8` and
`sky130_fd_pr__pfet_01v8` wrappers, with external four terminals and the
same real TT/SS/FF/FS/SF fragments and -40/27/125 C temperatures as the
frozen 15-corner suite. Supply remains the corresponding 1.98/1.80/1.62 V
for provenance; independent ideal gate/drain sources set the explicit
type-oriented `(gate, drain)` bias below, source/body at the appropriate
rail. Save external signed `VG-VS`, `VD-VS`, `VB-VS` and, separately, NFET
`VGS/VDS` or PFET `VSG/VSD`. **Do not** replace model-internal normalized
`vgs/vds` with terminal quantities. Every standalone probe includes an
oriented zero-volt series drain-current sensor, including null controls;
record its signed output independently from internal model `id`.
Calibration geometries are W/L
`(2.0/0.30) µm` and `(20.0/1.00) µm`; sealed holdout geometry is
`(7.0/0.60) µm`. These are standalone probe geometries, not new OTA design
variables or bounds. Preflight must verify legal model bin selection; if a
geometry is unsupported, stop and request a revised approved protocol,
not silently substitute one.

The **12 calibration cells**, expressed as type-oriented gate/drain volts,
are `(0,0)`, `(0,0.8)`, `(0.25,0.8)`, `(0.45,0.8)`, `(0.60,0.8)`,
`(0.75,0.8)`, `(0.90,0.8)`, `(1.20,0.8)`, `(0.90,0.02)`,
`(1.20,0.05)`, `(0.90,0.20)`, `(0.90,-0.10)`.
This covers a null-current control, nominal off/leakage, multiple
inversion strengths around published NFET/PFET threshold ranges, large
and small drain headroom, and a reverse-bias parser control. There are
`2 types x 5 processes x 3 temperatures x 2 geometries x 12 cells = 720`
one-OP-process cells. Reverse bias is outside the PDK's forward VDS range:
it must be labeled `out_of_model_forward_range/reverse_control`, rejected
from any forward threshold fit, and used only to check signs and fail-closed
behavior. `VGS=VDS=0` is a numerical null, not an assertion that leakage
must vanish at nonzero VDS.

The **six sealed holdout cells**, on the disjoint geometry, are
`(0,0.6)`, `(0.35,0.6)`, `(0.55,0.6)`, `(0.80,0.6)`, `(1.00,0.03)`,
`(1.00,-0.05)`. They cost
`2 types x 5 processes x 3 temperatures x 1 geometry x 6 cells = 180`
OP processes. The bias grid and seed `97012` are fixed in Phase A; results
must not be opened, summarized or used for threshold selection before a
candidate rule and its code/test hash are frozen. This is a held-out
**bias/geometry split within one compact-model family**, not independent
silicon characterization or an unseen process/temperature family.

Two additional branch circuits at each of the same 15 process/temperature
conditions cost 30 OP processes: a two-NFET current-splitter with separate
zero-volt series source sensors on input and tail paths, and a diode-plus-
mirror PFET branch with source sensors on both load paths. Biases and
geometries are fixed independently of the known OTA designs: W/L
`(7.0/0.60) µm`, oriented gate 0.90 V, positive oriented drain 0.80 V;
record every imposed node voltage and sensor orientation. These are
instrumentation/KCL checks, not an OTA performance proxy. Compare signed
source-sensor current and model Id after a declared orientation transform;
report residual in A and against `ABSTOL + RELTOL*max(|branch currents|)`.
If wrapper parasitics or unmodeled branches prevent a closed KCL relation,
mark the relation **unverified**; do not assert equality from internal Id.

## Recorded fields and validity rules

For every process, preserve netlist, expanded model fragments or their
content hashes, ngspice log, raw OP output, temperature/VDD application,
geometry/bin, command/version/environment and process-time ledger event.
Capture external D/G/S/B nodes and signed terminal differences;
model-internal `vgs`, `vds`, `vth`, `vdsat`, `id`, `gm`, `gds`, and if exposed
`qinv` and `vgsteff`, each with source, sign and SI unit. Derive
`vgs-vth` (V), `vds-vdsat` (V), `gm/abs(Id)` (1/V only above the numerical
floor), branch sensor current (A), node/KCL residual (A), model-validity
range flag, solver status and all missing/nonfinite flags. Preserve both
raw `Id` and oriented current; never take absolute values to erase a
reverse sign. Never count a failed, missing or invalid probe as a pass.

Preflight records actual ngspice `ABSTOL`, `RELTOL`, `VNTOL` and `GMIN`;
the [ngspice manual](https://ngspice.sourceforge.io/docs/ngspice-manual.pdf)
(section 11.1.2) lists default `ABSTOL=1 pA`, `RELTOL=0.001`,
`VNTOL=1 µV`, `GMIN=1e-12 S`, but the **configured** values control this
experiment. Set the *numerical interpretability floor* before opening
holdout: `I_num = max(10*configured_ABSTOL,
10*max_calibration_null_abs_residual_A)`, where null residual is the
independently sensed current mismatch at `(VGS,VDS)=(0,0)` after sensor
orientation, calculated separately for each type and P/T condition and
then pooled by the maximum. If null sensor data are missing, `I_num` is
unknown and any ratio/current-based rule is ineligible. The factor ten is
a preregistered numerical guard, not an amplifier design current or a
silicon noise specification. The old Task 9.6 `1e-12 A` gm/Id display
floor remains historical; it is **not** silently relabeled a physical
threshold. `Id != 0` or `gm > 0` alone is never enough for functional
validity.

Record `gm/abs(Id)` only when all operands are finite, `gm>=0` and
`abs(Id)>I_num`; otherwise store `null` with reason. Treat
`vds+1e-6 V>=vdsat` only as a model-saturation *equality* check inherited
from v2, not a physical headroom reserve. An observed negative or
out-of-model-range terminal bias remains invalid/inconclusive even if the
internal model outputs finite values. A device/branch with inconsistent
sensor sign, unresolved null floor or missing quantities is `UNKNOWN` for
any proposed v3 rule, never a positive.

## Freezing, coverage and stopping

Calibration labels are generated only from controlled bias direction,
model-valid range, measured branch sensor/KCL, resolved current above
`I_num`, and measured model saturation margin. Inversion degree is
described continuously by `gm/abs(Id)` and optional `qinv`/`vgsteff`;
the calibration grid itself does **not** create a role-specific amplifier
adequacy threshold. Before holdout, require for each type and all 15 P/T
conditions at least one resolved forward sample within 50 mV of model
`vgs-vth=0`, one forward sample above and below model `vds-vdsat=0`, and
one clear null and reverse control. If the fixed grid misses any cell,
record failure and stop with Decision C; do not adaptively add points.

Only a physically justified role-level rule, including a threshold
derivation independent of the known OTA cases, can be frozen for holdout.
Freeze its human text, exact evaluator version, threshold table with units,
calibration data hash, tests and candidate hash **before** opening held-out
results. The separately budgeted fresh 15-corner known-best OP diagnostic
is acquired and sealed immediately after preflight but is not opened for
interpretation until the candidate rule or no-rule status is frozen. If no
threshold emerges, open it only as a known diagnostic and then stop without
opening holdout as validation of an incomplete rule. Unused processes stay
unspent. One holdout failure invalidates that frozen proposal. No threshold retuning on
the same holdout, no automatic extra budget, no v2 reinterpretation.
