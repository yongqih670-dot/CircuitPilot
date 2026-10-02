# Preparation check notes

All failures here concern this new, unapproved preparation work, not historical research results.

The first synthetic test collection used a helper named `setup`, which pytest treated as a legacy module setup hook: 71 setup errors, no test execution and no SPICE launch. The helper was renamed; initial XML is preserved and later all-pass XMLs are separate.

The final no-process integrity audit exposed a Windows Python `platform.platform()` fallback to a system `cmd/ver` subprocess. The audit's process guard blocked it. This was not an ngspice call. New host identity capture now uses `sys.getwindowsversion`, environment architecture and pointer-size APIs without a subprocess. A guarded environment-capture regression and a fresh full candidate/source binding replace the unapproved draft identity; the parent A/A.1/B0/B1/B2 identities stay untouched.

Real ngspice starts in this task: 0. Actual OTA calibration/holdout samples generated: 0. Mock processes and fake sample vectors are not independent circuit data.
