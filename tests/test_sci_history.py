import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import sci_history


class SciHistoryTests(unittest.TestCase):
    def test_history_roots_are_scoped_to_registered_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            project = Path(tmp) / "project"
            extra = Path(tmp) / "explicit"
            (repo / "json").mkdir(parents=True)
            (repo / "json/exp.json").write_text(json.dumps({"root_dir": str(project)}))
            with mock.patch.dict("os.environ", {"SCI_ROOT_DIR": str(extra)}):
                roots = sci_history.discover_history_roots(repo)
            self.assertEqual(set(roots), {project, extra})

    def descriptor(self, root):
        return {
            "descriptor_type": "simulation",
            "root_dir": str(root),
            "experiment": "exp",
            "scarab_path": str(root / "Mobius"),
            "configurations": {
                "baseline": {"params": "", "binary": "scarab_current"},
                "candidate": {"params": "", "binary": "scarab_current"},
                "extra": {"params": "", "binary": "scarab_current"},
            },
            "collect_stats": {"configs": ["baseline", "candidate"]},
            "visualize": {"baseline": "baseline"},
        }

    def test_resolve_baseline_and_comparators_honors_collect_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            descriptor = self.descriptor(Path(tmp))
            baseline, comparators, selected = sci_history.resolve_baseline_and_comparators(descriptor)
            self.assertEqual(baseline, "baseline")
            self.assertEqual(comparators, ["candidate"])
            self.assertEqual(selected, ["baseline", "candidate"])

    def test_resolve_baseline_allows_single_config_absolute_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            descriptor = self.descriptor(Path(tmp))
            descriptor["configurations"] = {
                "baseline_only": {"params": "", "binary": "scarab_current"},
            }
            descriptor["collect_stats"] = {"configs": ["baseline_only"]}
            descriptor["visualize"] = {"baseline": "baseline_only"}
            baseline, comparators, selected = sci_history.resolve_baseline_and_comparators(descriptor)
            self.assertEqual(baseline, "baseline_only")
            self.assertEqual(comparators, [])
            self.assertEqual(selected, ["baseline_only"])

    def test_resolve_baseline_override_reorders_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            descriptor = self.descriptor(Path(tmp))
            baseline, comparators, selected = sci_history.resolve_baseline_and_comparators(
                descriptor, baseline_override="candidate"
            )
            self.assertEqual(baseline, "candidate")
            self.assertEqual(comparators, ["baseline"])
            self.assertEqual(selected, ["baseline", "candidate"])

    def test_resolve_baseline_override_must_be_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            descriptor = self.descriptor(Path(tmp))
            with self.assertRaisesRegex(ValueError, "collect_stats.configs"):
                sci_history.resolve_baseline_and_comparators(
                    descriptor, baseline_override="extra"
                )

    def test_history_round_trip_and_latest_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            root = Path(tmp) / "root"
            (repo / "json").mkdir(parents=True)
            descriptor = self.descriptor(root)
            descriptor_path = repo / "json" / "exp.json"
            descriptor_path.write_text(json.dumps(descriptor), encoding="utf-8")

            start = sci_history.build_run_start(
                repo_root=repo,
                descriptor_name="exp",
                descriptor_path_value=descriptor_path,
                descriptor=descriptor,
                argv=["sci", "--sim", "exp"],
                run_id="abc",
            )
            sci_history.append_run_event(start, descriptor)
            sci_history.append_run_event(sci_history.build_run_finish(start, returncode=0), descriptor)

            runs = sci_history.load_runs(repo, root_dirs=[root])
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["status"], "ok")
            name, path, record = sci_history.resolve_result_target(repo, "0")
            self.assertEqual(name, "exp")
            self.assertEqual(path, descriptor_path)
            self.assertIsNotNone(record)

    def test_descriptor_target_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "json").mkdir(parents=True)
            path = repo / "json" / "foo.json"
            path.write_text("{}", encoding="utf-8")
            name, resolved, record = sci_history.resolve_result_target(repo, "foo")
            self.assertEqual(name, "foo")
            self.assertEqual(resolved, path)
            self.assertIsNone(record)

    def test_status_probe_parses_summary_counts(self):
        status = """PRINTING SUMMARY TABLE:
Configuration | Completed | Failed | Failed - Prep | Running | Pending | Non-existant | Total
---------------------------------------------------------------------------------------------
baseline      | 105       | 3      | 0             | 0       | 0       | 0            | 108
candidate     | 104       | 0      | 1             | 2       | 0       | 1            | 108
"""
        probe = sci_history.status_probe(status, 0)
        self.assertTrue(probe["summary_present"])
        self.assertEqual(probe["counts"]["failed"], 3)
        self.assertEqual(probe["counts"]["failed_prep"], 1)
        self.assertEqual(probe["counts"]["running"], 2)
        self.assertIn("status summary reports 4 failed run(s)", probe["warnings"])
        self.assertIn("status summary reports 2 active or pending run(s)", probe["warnings"])
        self.assertIn("status summary reports 1 non-existent run(s)", probe["warnings"])


if __name__ == "__main__":
    unittest.main()
