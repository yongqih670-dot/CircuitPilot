"""No-real-process pytest guard and identity binding for B0 XML artifacts."""

import subprocess
import pytest

from circuitpilot.task9_9_spec import candidate_identity_hash


@pytest.fixture(scope="session", autouse=True)
def b0_process_guard(record_testsuite_property):
    identity = candidate_identity_hash()
    original = subprocess.Popen
    def forbidden(*args, **kwargs):
        pytest.fail("B0 forbids every real subprocess, including ngspice/version probes")
    subprocess.Popen = forbidden
    record_testsuite_property("candidate_benchmark_hash", identity)
    record_testsuite_property("b0_real_ngspice_starts", "0")
    try:
        yield
        assert candidate_identity_hash() == identity
    finally:
        subprocess.Popen = original
