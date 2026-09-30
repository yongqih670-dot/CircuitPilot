# Design intent and operating-region requirements (Task 9.7 Phase A)

Status: interpretation and source audit, not a benchmark amendment. Frozen
v2 is still the scoring authority. The selected seven-device Miller OTA,
12 design variables, 15 corners and gain/UGF/PM/power/output/slew thresholds
are unchanged. The question is whether *future* semantics should continue to
require `model-internal VGS > VTH` for every named device.

## Four different claims

| Question | Evidence needed | What it does **not** establish |
| --- | --- | --- |
| Is a device conducting? | Signed terminal/model Id, independently sensed branch current where possible, numerical floor, and bias direction. | Adequate gain or inversion; `VGS <= VTH` is not zero current. |
| Does it satisfy the compact-model saturation-voltage test? | Valid signed/model-normalized `VDS`, `VDSAT` and their margin, with PDK range check. | Infinite output resistance or enough transconductance. |
| Is its inversion degree appropriate for its role? | Calibrated `gm/abs(Id)` and, if accessible, model `qinv`/`vgsteff`, plus an independently justified role-level target. | A universal `VGS > VTH` requirement. |
| Does the circuit meet its specified function? | Fresh 15-corner OP/AC/transient matrix and all frozen hard specifications. | That every device-level margin is safe, reliable or production-qualified. |

The [ngspice BSIM4 output list](https://ngspice.sourceforge.io/docs/ngspice-manual.pdf)
(section 27.6.9) explicitly provides `id`, `gm`, `gds`, `vth`, `vdsat`,
`vgs`, `vds`, `qinv` and `vgsteff`; it does **not** provide a categorical
"useful OTA device" flag. The manual also recognizes subthreshold
conduction in BSIM-family MOS models (section 1.1.3). The
[Berkeley BSIM4 model description](https://www.bsim.berkeley.edu/models/bsim4/)
identifies BSIM4 as a physics-based, threshold-voltage-based compact model.
The [published SKY130 NFET model card](https://github.com/google/skywater-pdk-libs-sky130_fd_pr/blob/main/cells/nfet_01v8/sky130_fd_pr__nfet_01v8.pm3.spice)
includes subthreshold parameters such as `voff` and `nfactor`; the current
upstream file is contextual primary evidence, **not** a substitute for the
project's content-locked model tree. Thus a sharp zero-current inference
from the sign of `VGS-VTH` is not physically or model-documentarily valid.
The **actual pinned installation** independently confirms `level=54`
(BSIM4) and `voff`/`nfactor` in both
`sky130_fd_pr__nfet_01v8.pm3.spice` (SHA-256
`6a1254b3af66d379c5a7944ed0b5c71f739b6055b905b78f32a9fb51539e1a54`)
and `sky130_fd_pr__pfet_01v8.pm3.spice` (SHA-256
`4a634f10ffd773e92e8e95ef1dec820534172164a696ea0f10c19a825cfd6656`),
under locked PDK revision `026824c7969ce6f4fc9678e6ca04b0a06a596c4b`.

SKY130's [official device details](https://skywater-pdk.readthedocs.io/en/main/rules/device-details.html)
give model-valid external voltage ranges of `0..1.95 V` for NFET VDS/VGS,
`-1.95..0 V` for PFET VDS/VGS, and type-specific body-bias ranges. These
ranges are **model validity**, not an inversion-strength threshold. The
frozen high-supply corner is 1.98 V; that fact alone neither proves nor
disproves an individual device's validity, so Phase B must check actual
external terminal differences and flag any excursion separately. It may not
silently remove the corner or convert an out-of-range model result into a
physical pass. Reverse-VDS controls are intentionally outside the stated
forward range and are rejection/diagnostic controls, not calibration of a
forward-bias threshold.

## Project-specific assessment

Task 7's frozen `MEASUREMENT_SEMANTICS.md` explicitly made all seven
devices pass a long-channel `VGS>VTH` proxy and saturation inequality.
Task 9.5 improved only the saturation-voltage side to model `VDSAT`,
retaining a conservative on rule because historical OP vectors did not
contain per-device Id. These are reproducibility-driven **benchmark choices**.
The reviewed protocol supplies no independent per-role current, charge,
noise, offset, distortion or inversion-efficiency requirement that entails
`VGS>VTH` for all seven devices, including diode-connected mirror M3 and
the M1/M2 input pair. Conversely, mirror/load/tail/stage devices do need
correct bias direction and adequate current/headroom for the chosen OTA;
passing gain/UGF/PM/slew alone is not permission to discard all device-level
checks.

The Task 9.6 *known baseline* has three failing v2 corners. Its separately
measured rejected devices carried roughly 1.6–3.0 microampere internal Id
and nonzero gm; this refutes the phrase "zero-current/off circuit" for
those measurements, but does not establish every branch's independent
current or the best design's Id. The Task 9.6 *best complete design* passes
all frozen **performance** minima at all 15 corners but fails the v2 region
predicate in three, hence remains v2-infeasible. The best design has **not**
yet received fresh 15-corner per-device Id/branch probes. Neither design,
nor a neighborhood chosen from their results, is an independent holdout.

Open questions: whether model `qinv`/`vgsteff` are exposed through this
specific SKY130A wrapper in ngspice-46; whether an inversion-efficiency
target can be justified for each OTA role; whether a compact-model Id equals
an externally instrumented branch current after wrapper parasitics; and
whether all frozen high-VDD device voltages stay within the published model
validity range. No one of these is assumed true in Phase A. The only current
decision is to **retain v2 pending independent calibration and validation**;
this is not adoption or implementation of v3.
