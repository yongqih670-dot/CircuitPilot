"""No-simulation tests for the separately authorized, durable revision-2 ledger."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from circuitpilot.task9_7_revision_2_budget import (
    AUTH_SHA256, PLAN_SHA256, BudgetExhausted, BudgetLedger,
)


def _fake(*_args, **_kwargs):
    return SimpleNamespace(elapsed_seconds=0.01, returncode=0)


def test_durable_metering_and_resume(tmp_path: Path) -> None:
    netlist = tmp_path / "case.cir"
    netlist.write_text("* test\n.end\n", encoding="ascii")
    path = tmp_path / "ledger.jsonl"
    with BudgetLedger(path) as ledger:
        for index in range(2):
            ledger.run("metering_coordinate_parser_preflight", f"case{index}", netlist,
                       executable="unused", log_path=tmp_path / "log", runner=_fake)
        assert ledger.process_count == 2
        assert ledger.activity_counts["metering_coordinate_parser_preflight"] == 2
        with pytest.raises(RuntimeError, match="already launched"):
            ledger.run("metering_coordinate_parser_preflight", "case0", netlist,
                       executable="unused", log_path=tmp_path / "log", runner=_fake)
    with BudgetLedger(path) as resumed:
        assert resumed.process_count == 2
        assert not resumed.summary()["orphaned_sequences_charged_at_full_timeout"]
        assert len(path.read_text(encoding="utf-8").splitlines()) == 4


def test_failed_start_is_charged(tmp_path: Path) -> None:
    netlist = tmp_path / "case.cir"
    netlist.write_text("* test\n.end\n", encoding="ascii")
    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic process failure")
    with BudgetLedger(tmp_path / "ledger.jsonl") as ledger:
        with pytest.raises(RuntimeError, match="synthetic"):
            ledger.run("metering_coordinate_parser_preflight", "fail", netlist,
                       executable="unused", log_path=tmp_path / "log", runner=fail)
        assert ledger.process_count == 1
        assert ledger.finishes[1]["status"].startswith("RuntimeError")


def test_orphan_reserves_timeout_and_activity_ceiling(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with BudgetLedger(path) as ledger:
        for index in range(8):
            ledger._append({"type": "start", "sequence": index + 1,
                            "activity": "metering_coordinate_parser_preflight",
                            "case_id": f"orphan{index}", "timestamp_utc": "2026-09-30T03:40:30+00:00",
                            "reserved_timeout_seconds": 30.0,
                            "approved_plan_sha256": PLAN_SHA256,
                            "authorization_sha256": AUTH_SHA256})
        assert ledger.process_count == 8
        assert ledger.simulator_seconds == 240.0
        with pytest.raises(BudgetExhausted, match="allocation"):
            ledger.require_capacity("metering_coordinate_parser_preflight")
    with BudgetLedger(path) as resumed:
        assert resumed.process_count == 8
        assert resumed.summary()["orphaned_sequences_charged_at_full_timeout"] == list(range(1, 9))
