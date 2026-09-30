# Branch-probe circuit specification (revision 2)

The two complete `*.cir.in` files in this directory are ngspice netlists after the eight `__TOKEN__` substitutions. Rendering is deterministic (`scripts/task9_7_revision_2_check.py:render`). Runtime model paths must be the already pinned, existing invariant and P/T corner includes; output paths must be writable. Do not run the templates as-is. Both use `.option scale=1u`, so `W=7 L=0.6` mean µm. The `@m.x*.m...` internal vectors follow the same ngspice subcircuit addressing used by the frozen OTA measurement code. Their runtime availability and PFET sign must be confirmed in the eight-process preflight, not presumed from this static check.

## NFET current splitter

| Device | D | G | S | B | Excitation |
|---|---|---|---|---|---|
| XM1 | d1 | g1 | s1 | 0 | `VG1` sets **gate-to-ground** 0.9 V; `VCLAMP1` sets d1 = 0.8 V |
| XM2 | d2 | g2 | s2 | 0 | `VG2` sets gate-to-ground 0.9 V; `VCLAMP2` sets d2 = 0.8 V |
| XMT | td | gt | 0 | 0 | `VGT` sets gate-to-ground 0.9 V; drain/tail voltage is solved |

`VDD` sets vdd to the corner supply. Each clamp is positive vdd → drain at `VDD−0.8`, making the drain 0.8 V relative to ground. Zero-volt `VS1` is positive s1 → tail, `VS2` positive s2 → tail, and `VST` positive tail → td. Thus the *measured external-source* KCL at tail is `−i(VS1)−i(VS2)+i(VST)=0` (or its negative). Accept only finite currents with absolute residual `<= 3·10⁻¹² A + 10⁻³·(|i(VS1)|+|i(VS2)|+|i(VST)|)`; this is a metering tolerance, not a device-function threshold. Actual `VGS(XM1/2)=0.9−V(s1/s2)` and `VDS(XM1/2)=0.8−V(s1/s2)` must be measured, never asserted to be 0.9/0.8 V. The tail drain voltage is solved by the three-FET circuit. If the DC operating point is absent, multi-valued, or inconsistent, the probe fails rather than being repaired post hoc.

## PFET diode-connected current mirror

| Device | D | G | S | B | Excitation |
|---|---|---|---|---|---|
| XMREF | dref | gref | sref | vdd | `IREF` draws 10 µA from mirror to ground; `VDRREF` and `VGREF` are zero-V meters |
| XMOUT | dout_int | gout | sout | vdd | `VOUTD` fixes dout = VDD−0.8 V; gate is tied to mirror by zero-V `VGOUT` |

`VSREF` and `VSOUT` are zero-V source-leg meters, positive vdd → source. `VDRREF` is positive dref → mirror. `VGREF` is positive mirror → gref; `VGOUT` positive mirror → gout. `VIR` is positive mirror → iref_top, then `IREF iref_top 0 DC 10u` sinks current. `VDR_OUT` is positive dout_int → dout; `VOUTD` is positive dout → ground. Consequently `V(dref)=V(gref)=V(mirror)` and `V(sref)=V(sout)=VDD`. For XMREF, oriented `VSG=VSD=VDD−V(mirror)` **is a solved unknown**. No 0.9 V gate source or independent 0.8 V drain source is connected to XMREF. For XMOUT, `VSG=VDD−V(mirror)` is solved while oriented `VSD=0.8 V` is imposed. Do not claim the 10 µA reference source forces exactly 10 µA through the model internal channel `Id`: gate/bulk and sensor currents are independently checked.

The mirror-node external-source KCL is `−i(VDRREF)+i(VGREF)+i(VGOUT)+i(VIR)=0`; tolerance `4·10⁻¹² A + 10⁻³·Σ|four currents|`. The output-drain node KCL is `−i(VDR_OUT)+i(VOUTD)=0`; tolerance `2·10⁻¹² A + 10⁻³·Σ|two currents|`. `i(VSREF)`/`i(VSOUT)` measure source-leg terminal currents. Do not assert supply-node KCL from only those two sensors: bulk terminals also connect to vdd.

At `iref_top`, `−i(VIR)+10 µA=0` must also hold within `2·10⁻¹² A + 10⁻³·(|i(VIR)|+10 µA)`; this checks the reference-current injection independently of the model-internal channel current.

The external signed port voltages and measured source currents are circuit-level quantities; internal `@m.xm*.m... [id]` is the model's intrinsic, model-oriented channel quantity. They are **not interchangeable**, especially with model parasitics or PFET sign normalization. Record both, including discrepancy, rather than inserting an unproved equality into an acceptance test. Every device vector includes `id`, `vgs`, `vds`, `vth`, `vdsat`, `gm`, `gds`; OP files record all named terminal voltages and sensors. Derived `gm/abs(Id)` is defined only if `Id` passes the numerical validity floor, otherwise missing/undefined.

## Static gate before any simulation

Run `C:\Anaconda\python.exe scripts/task9_7_revision_2_check.py` and its tests. The checker substitutes a nominal test case, requires the exact preregistered V/I/X set, D/G/S/B and model/geometry, exact source values and polarity, all device vectors, and KCL source incidence. It rejects extra bias sources, missing zero-V meters, reversed sensors, unbound tokens, and a nonzero diode-connection meter. At Phase B execution, rerun this check for each rendered P/T netlist and verify corner include paths/checksums and output paths. Static topology can rule out known overconstraints and missing connections; it cannot prove nonlinear DC uniqueness or model convergence. A failed/ambiguous OP is an explicit failed probe, not an invitation to change the circuit.
