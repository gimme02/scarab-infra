"""Exercise CLI history, real IPC comparison, and failed-launch recording."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import sci_history

SOURCE = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader("sci_cli_tests", str(SOURCE / "sci"))
spec = importlib.util.spec_from_loader(loader.name, loader)
sci = importlib.util.module_from_spec(spec)
loader.exec_module(sci)


class HistoryCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        (self.repo / "json").mkdir(parents=True)
        (self.repo / "workloads").mkdir()
        shutil.copy2(SOURCE / "compare_ipc.py", self.repo / "compare_ipc.py")
        self.desc = {
            "root_dir": str(self.root / "data"), "experiment": "exp",
            "configurations": {"baseline": {}, "candidate/v1": {}},
            "visualize": {"baseline": "baseline"},
        }
        self.path = self.repo / "json/exp.json"
        self.path.write_text(json.dumps(self.desc))
        db = {"suite": {"subsuite": {"workload": {
            "simpoints": [{"cluster_id": 1, "weight": 1.0}]
        }}}}
        (self.repo / "workloads/workloads_db.json").write_text(json.dumps(db))
        for config, ipc in [("baseline", 1), ("candidate-v1", 2)]:
            directory = sci_history.experiment_dir(self.desc) / config / "suite/subsuite/workload/1"
            directory.mkdir(parents=True)
            (directory / "core.stat.0.out").write_text(
                f"Periodic: Cycles: 100 Instructions: {100 * ipc} IPC: {ipc}.0000\n"
                f"Cumulative: Cycles: 200 Instructions: {200 * ipc} IPC: {ipc}.0000\n"
            )
        for patcher in [
            mock.patch.object(sci, "REPO_ROOT", self.repo),
            mock.patch.object(sci_history, "discover_history_roots", return_value=[Path(self.desc["root_dir"])]),
            mock.patch.object(sci, "read_descriptor", return_value=(self.path, self.desc)),
        ]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def launch(self, error=None):
        with mock.patch.object(sci, "handle_descriptor_action", side_effect=error):
            return sci.run_sim_with_history("exp")

    def cli(self, *args):
        output = io.StringIO()
        with mock.patch("sys.argv", ["sci", *args]), contextlib.redirect_stdout(output):
            code = sci.main()
        return code, output.getvalue()

    def test_history_index_and_real_result_table(self):
        self.assertEqual(self.launch(), 0)
        code, output = self.cli("--history", "1")
        self.assertEqual(code, 0)
        self.assertIn("exp", output)
        with mock.patch.object(sci, "_run_status_probe_for_result", return_value=("", {"summary_present": True})) as probe:
            code, output = self.cli("--result", "0", "--all", "--ipc-type", "cumulative")
        self.assertEqual(code, 0, output)
        self.assertIn("2.0000 (+100.00%)", output)
        self.assertIn("ipc_type: cumulative", output)
        probe.assert_called_once_with(str(self.path.resolve().with_suffix("")))

    def test_system_exit_is_recorded_as_failure(self):
        with self.assertRaises(SystemExit):
            self.launch(SystemExit(2))
        run = sci_history.load_runs(self.repo)[0]
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["returncode"], 2)

    def test_exception_is_recorded_as_failure(self):
        with self.assertRaisesRegex(ValueError, "invalid workload"):
            self.launch(ValueError("invalid workload"))
        self.assertEqual(sci_history.load_runs(self.repo)[0]["status"], "failed")

    def test_rejects_result_modifiers_without_result(self):
        code, output = self.cli("--history", "--top", "1")
        self.assertEqual(code, 1)
        self.assertIn("only valid with --result", output)

    def test_result_warns_when_recorded_descriptor_changes(self):
        self.launch()
        self.path.write_text(json.dumps(self.desc, indent=2))
        with mock.patch.object(sci, "_run_status_probe_for_result", return_value=("", {"summary_present": True})):
            code, output = self.cli("--result", "0")
        self.assertEqual(code, 0, output)
        self.assertIn("descriptor hash changed", output)


if __name__ == "__main__":
    unittest.main()
