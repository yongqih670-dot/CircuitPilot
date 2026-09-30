"""No-ngspice regression tests for Task 9.7 controlled recovery."""

from __future__ import annotations

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from task9_7_revision_2_recovery_check import (
    NEW, OLD, check_template_equivalence, localization_netlist,
)
from circuitpilot.task9_7_revision_2_recovery_budget import (
    RecoveryBudgetLedger, validate_measurement,
)


class RecoveryStaticTests(unittest.TestCase):
    def test_node_rename_is_exact_and_electrically_equivalent(self) -> None:
        check_template_equivalence()
        self.assertIn("XMT td gtail 0 0", NEW.read_text(encoding="utf-8"))
        self.assertIn("XMT td gt 0 0", OLD.read_text(encoding="utf-8"))

    def test_localization_changes_export_only(self) -> None:
        original = OLD.read_text(encoding="utf-8")
        for key, value in {"__INVARIANT_PATH__": "model/inv", "__NFET_CORNER_PATH__": "model/n",
                           "__PFET_CORNER_PATH__": "model/p", "__TEMP_C__": "27", "__VDD_V__": "1.8",
                           "__VDD_MINUS_0P8_V__": "1", "__OP_OUTPUT_PATH__": "op.dat",
                           "__DEVICE_OUTPUT_PATH__": "device.dat"}.items():
            original = original.replace(key, value)
        localized = localization_netlist(original, vdd_v=1.8, temperature_c=27,
                                         expected_includes=("model/inv", "model/n", "model/p"))
        self.assertEqual(original.replace(" v(gt) v(s1)", " v(s1)"), localized)

    def test_measurement_error_cases(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp)
            log, output = path / "ngspice.log", path / "op.dat"
            export = [(output, ["v(a)"])]
            output.write_text("a v(a)\n0 1\n", encoding="utf-8")
            log.write_text("PPerror: expression invalid\nNo. of Data Rows : 1\nngspice done\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "log error"):
                validate_measurement("", log, export)
            log.write_text("ngspice done\n", encoding="utf-8")
            output.unlink()
            with self.assertRaisesRegex(ValueError, "missing or empty"):
                validate_measurement("", log, export)
            output.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing or empty"):
                validate_measurement("", log, export)
            output.write_text("a v(wrong)\n0 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "columns"):
                validate_measurement("", log, export)
            output.write_text("a v(a)\n0 nan\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "nonfinite"):
                validate_measurement("", log, export)

    def test_returncode_zero_with_pperror_charged_as_measurement_failure(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp)
            output, log, netlist = path / "op.dat", path / "ngspice.log", path / "circuit.cir"
            netlist.write_text(f"wrdata {output} v(a)\n", encoding="utf-8")
            def fake_runner(*_args, **_kwargs):
                log.write_text("PPerror: output failed\nngspice done\n", encoding="utf-8")
                output.write_text("a v(a)\n0 1\n", encoding="utf-8")
                return SimpleNamespace(returncode=0, elapsed_seconds=0.01)
            with RecoveryBudgetLedger(path / "ledger.jsonl") as ledger:
                with self.assertRaisesRegex(ValueError, "log error"):
                    ledger.run("metering_coordinate_parser_preflight", "test_pperror", netlist,
                               executable="fake", log_path=log, runner=fake_runner)
                self.assertEqual(ledger.process_count, 8)
                finish = ledger.finishes[8]
                self.assertEqual(finish["process_status"], "success")
                self.assertIn("PPerror", finish["measurement_status"])

    def test_stale_output_rejected_before_launch(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp)
            output, log, netlist = path / "op.dat", path / "ngspice.log", path / "circuit.cir"
            netlist.write_text(f"wrdata {output} v(a)\n", encoding="utf-8")
            output.write_text("a v(a)\n0 1\n", encoding="utf-8")
            with RecoveryBudgetLedger(path / "ledger.jsonl") as ledger:
                with self.assertRaisesRegex(RuntimeError, "stale"):
                    ledger.run("metering_coordinate_parser_preflight", "test_stale", netlist,
                               executable="fake", log_path=log)
                self.assertEqual(ledger.process_count, 7)


if __name__ == "__main__":
    unittest.main()
