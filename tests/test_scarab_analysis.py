import csv
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scarab_stats import Analysis, Bar, Breakdown, Metric, stat_aggregator
from scarab_stats.analysis import AnalysisValidationError, MetricComputationError, _Formula
from scarab_stats.reaggregate_stats import main as reaggregate_main
from scarab_stats.scarab_stats import stat_files
from scripts import utilities


BRANCH_COMPONENTS = {
    "Correct": (
        'stat("MAIN_CBR_CORRECT_count") + '
        'stat("MAIN_CBR_CORRECT_BTB_MISS_NT_NT_count")'
    ),
    "Recover @ Execute": (
        'stat("MAIN_CBR_RECOVER_AT_EXEC_count") + '
        'stat("MAIN_CBR_RECOVER_BTB_MISS_T_NT_count") + '
        'stat("MAIN_CBR_RECOVER_BTB_MISS_NT_T_count")'
    ),
    "Recover @ Decode": (
        'stat("MAIN_CBR_RECOVER_AT_DECODE_count") + '
        'stat("MAIN_CBR_RECOVER_BTB_MISS_T_T_count")'
    ),
}
BRANCH_DENOMINATOR = " + ".join(f"({formula})" for formula in BRANCH_COMPONENTS.values())
BRANCH_STATS = (
    "MAIN_CBR_CORRECT_count",
    "MAIN_CBR_CORRECT_BTB_MISS_NT_NT_count",
    "MAIN_CBR_RECOVER_AT_EXEC_count",
    "MAIN_CBR_RECOVER_BTB_MISS_T_NT_count",
    "MAIN_CBR_RECOVER_BTB_MISS_NT_T_count",
    "MAIN_CBR_RECOVER_AT_DECODE_count",
    "MAIN_CBR_RECOVER_BTB_MISS_T_T_count",
)


def workload_db():
    def workload():
        return {
            "simulation": {
                "prioritized_mode": "memtrace",
                "memtrace": {"image_name": "test"},
            },
            "simpoints": [
                {"cluster_id": 1, "segment_id": 0, "weight": 0.25},
                {"cluster_id": 2, "segment_id": 1, "weight": 0.75},
            ],
        }

    return {"suite": {"subsuite": {"w1": workload(), "w2": workload()}}}


def descriptor(root):
    return {
        "descriptor_type": "simulation",
        "root_dir": str(root),
        "experiment": "experiment",
        "architecture": "test",
        "traces_dir": str(root / "traces"),
        "top_simpoint": False,
        "configurations": {"baseline": {}, "candidate": {}},
        "simulations": [
            {
                "suite": "suite",
                "subsuite": "subsuite",
                "workload": None,
                "cluster_id": None,
                "simulation_type": "memtrace",
                "warmup": None,
            }
        ],
    }


def write_collected_csv(
    path,
    desc,
    db,
    missing_candidate_w1_cluster2=False,
    missing_branch_operand=False,
    zero_branch_w2=False,
):
    tasks = utilities.expand_simulation_tasks(desc, db)
    labels = [
        f"{task['csv_config']} {task['suite']}/{task['subsuite']}/{task['workload']} {task['cluster_id']}"
        for task in tasks
    ]

    stats = {
        "Periodic_Instructions": [],
        "Periodic_Cycles": [],
        "A_count": [],
        "B_count": [],
        "A_total_count": [],
        "B_total_count": [],
        **{name: [] for name in BRANCH_STATS},
    }
    for task in tasks:
        workload = task["workload"]
        config = task["config"]
        instructions = 100.0 if workload == "w1" else 200.0
        baseline_cycles = 100.0
        cycles = baseline_cycles if config == "baseline" else 50.0
        if missing_candidate_w1_cluster2 and config == "candidate" and workload == "w1" and task["cluster_id"] == "2":
            cycles = float("nan")
        stats["Periodic_Instructions"].append(instructions)
        stats["Periodic_Cycles"].append(cycles)

        if workload == "w1" and config == "baseline":
            a, b = 10.0, 30.0
        elif workload == "w1":
            a, b = 20.0, 20.0
        elif config == "baseline":
            a, b = 20.0, 20.0
        else:
            a, b = 40.0, 40.0
        stats["A_count"].append(a)
        stats["B_count"].append(b)
        stats["A_total_count"].append(a * 10)
        stats["B_total_count"].append(b * 10)

        if workload == "w1" and config == "baseline":
            branch_values = (900.0, 50.0, 30.0, 10.0, 5.0, 3.0, 2.0)
        elif workload == "w1":
            branch_values = (880.0, 40.0, 50.0, 20.0, 5.0, 3.0, 2.0)
        elif config == "baseline":
            branch_values = (1800.0, 100.0, 60.0, 20.0, 10.0, 6.0, 4.0)
        else:
            branch_values = (1600.0, 100.0, 200.0, 80.0, 10.0, 6.0, 4.0)
        if zero_branch_w2 and workload == "w2":
            branch_values = (0.0,) * len(BRANCH_STATS)
        cluster_factor = 1.0 if str(task["cluster_id"]) == "1" else 3.0
        for name, value in zip(BRANCH_STATS, branch_values):
            weighted_value = value * cluster_factor
            if (
                missing_branch_operand
                and name == "MAIN_CBR_RECOVER_AT_DECODE_count"
                and config == "candidate"
                and workload == "w1"
                and str(task["cluster_id"]) == "2"
            ):
                weighted_value = float("nan")
            stats[name].append(weighted_value)

    path.parent.mkdir(parents=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["stats", "write_protect", "groups", *labels])
        writer.writerow(["Periodic_Instructions", True, 0, *stats["Periodic_Instructions"]])
        writer.writerow(["Periodic_Cycles", True, 0, *stats["Periodic_Cycles"]])
        writer.writerow(["A_count", True, 7, *stats["A_count"]])
        writer.writerow(["B_count", True, 7, *stats["B_count"]])
        writer.writerow(["A_total_count", True, 7, *stats["A_total_count"]])
        writer.writerow(["B_total_count", True, 7, *stats["B_total_count"]])
        for name in BRANCH_STATS:
            writer.writerow([name, True, 0, *stats[name]])
        metadata = {
            "Experiment": [desc["experiment"]] * len(tasks),
            "Architecture": [desc["architecture"]] * len(tasks),
            "Configuration": [task["csv_config"] for task in tasks],
            "Workload": [
                f"{task['suite']}/{task['subsuite']}/{task['workload']}" for task in tasks
            ],
            "Segment Id": [task["segment_id"] for task in tasks],
            "Cluster Id": [task["cluster_id"] for task in tasks],
            "Weight": [task["weight"] for task in tasks],
            "Collect Failed": [False] * len(tasks),
        }
        for name, values in metadata.items():
            writer.writerow([name, True, 0, *values])
        writer.writerow(["IPC_total", True, 0, *([1.0] * len(tasks))])
        writer.writerow(["IPC", True, 0, *([1.0] * len(tasks))])


class TaskExpansionTests(unittest.TestCase):
    def test_expansion_preserves_weights_and_rejects_config_collision(self):
        desc = descriptor(Path("/tmp/root"))
        tasks = utilities.expand_simulation_tasks(desc, workload_db())
        self.assertEqual(len(tasks), 8)
        self.assertEqual([task["weight"] for task in tasks[:2]], [0.25, 0.75])

        desc["configurations"] = {"a/b": {}, "a-b": {}}
        with self.assertRaisesRegex(ValueError, "both map"):
            utilities.expand_simulation_tasks(desc, workload_db())

    def test_explicit_workload_can_resolve_across_subsuites(self):
        desc = descriptor(Path("/tmp/root"))
        desc["configurations"] = {"baseline": {}}
        desc["simulations"][0]["subsuite"] = None
        desc["simulations"][0]["workload"] = "w1"
        tasks = utilities.expand_simulation_tasks(desc, workload_db())
        self.assertEqual({task["subsuite"] for task in tasks}, {"subsuite"})
        self.assertEqual(len(tasks), 2)


class FormulaTests(unittest.TestCase):
    def test_formula_allows_only_stat_arithmetic(self):
        formula = _Formula('stat("a") / (stat("b") + 1)')
        self.assertEqual(formula.stats, ["a", "b"])
        self.assertAlmostEqual(formula.evaluate({"a": 6, "b": 2}), 2.0)
        with self.assertRaises(AnalysisValidationError):
            _Formula('__import__("os")')


class AnalysisTests(unittest.TestCase):
    def make_analysis(
        self,
        root,
        missing=False,
        missing_branch_operand=False,
        zero_branch_w2=False,
    ):
        desc = descriptor(root)
        descriptor_path = root / "descriptor.json"
        descriptor_path.write_text(json.dumps(desc), encoding="utf-8")
        csv_path = root / "simulations" / "experiment" / "collected_stats.csv"
        write_collected_csv(
            csv_path,
            desc,
            workload_db(),
            missing_candidate_w1_cluster2=missing,
            missing_branch_operand=missing_branch_operand,
            zero_branch_w2=zero_branch_w2,
        )
        patcher = mock.patch("scarab_stats.analysis.utilities.read_descriptor_from_json", return_value=workload_db())
        patcher.start()
        self.addCleanup(patcher.stop)
        return Analysis(descriptor_path, output_dir=root / "output")

    def test_branch_oracle_stats_reject_disabled_configs(self):
        with tempfile.TemporaryDirectory() as temp:
            analysis = self.make_analysis(Path(temp))
            oracle = Bar(
                name="oracle_accuracy",
                metric=Metric(
                    "oracle_tp",
                    stat="CRISP_BRANCH_TP_ORACLE_count",
                    mode="absolute",
                ),
            )
            with self.assertRaisesRegex(AnalysisValidationError, "unavailable for: baseline, candidate"):
                analysis.run(oracle)

            analysis.descriptor["configurations"]["candidate"]["params"] = (
                "--crisp_mode 4 --crisp_branch_oracle_enable=1"
            )
            self.assertTrue(analysis._branch_oracle_enabled("candidate"))
            self.assertFalse(analysis._branch_oracle_enabled("baseline"))
            analysis.configs = ["candidate"]
            normalized = Bar(
                name="normalized_oracle",
                metric=Metric(
                    "oracle_tp",
                    stat="CRISP_BRANCH_TP_ORACLE_count",
                    mode="normalized",
                ),
            )
            with self.assertRaisesRegex(AnalysisValidationError, "unavailable for: baseline"):
                analysis.run(normalized)

    def test_normalized_formula_and_subsuite_geomean(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            result = analysis.run(
                Bar(
                    name="ipc_workload",
                    metric=Metric(
                        "ipc",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                        mode="normalized",
                    ),
                    by="workload",
                ),
                Bar(
                    name="ipc_subsuite",
                    metric=Metric(
                        "ipc",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                        mode="normalized",
                    ),
                    by="subsuite",
                ),
            )
            workload = result.data[
                (result.data["plot"] == "ipc_workload")
                & (result.data["config"] == "candidate")
            ]
            self.assertEqual(workload["value"].tolist(), [2.0, 2.0])
            subsuite = result.data[
                (result.data["plot"] == "ipc_subsuite")
                & (result.data["config"] == "candidate")
            ]
            self.assertAlmostEqual(float(subsuite.iloc[0]["value"]), 2.0)
            self.assertTrue((root / "output" / "manifest.json").is_file())

    def test_partial_simpoints_renormalize_common_population(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root, missing=True)
            result = analysis.run(
                Bar(
                    name="ipc",
                    metric=Metric(
                        "ipc",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                        mode="normalized",
                    ),
                )
            )
            warnings = [warning for warning in result.warnings if warning["code"] == "partial_simpoints"]
            self.assertEqual(len(warnings), 1)
            self.assertAlmostEqual(warnings[0]["coverage"], 0.25)

            rerun = analysis.run(
                Bar(
                    name="ipc_rerun",
                    metric=Metric(
                        "ipc",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                        mode="normalized",
                    ),
                )
            )
            rerun_warnings = [
                warning for warning in rerun.warnings if warning["code"] == "partial_simpoints"
            ]
            self.assertEqual(len(rerun_warnings), 1)

    def test_subsuite_breakdown_preserves_geomean_total(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            result = analysis.run(
                Breakdown(
                    name="breakdown",
                    stat="A_count",
                    mode="normalized",
                    by="subsuite",
                )
            )
            candidate = result.data[
                (result.data["plot"] == "breakdown")
                & (result.data["config"] == "candidate")
            ]
            expected_total = math.sqrt(2.0)
            self.assertEqual(set(candidate["segment"]), {"A_count", "B_count"})
            self.assertAlmostEqual(float(candidate["value"].sum()), expected_total)
            for total in candidate["total"]:
                self.assertAlmostEqual(float(total), expected_total)
            lower, upper = result.plots["breakdown"].axes[0].get_ylim()
            self.assertEqual(lower, 0.0)
            self.assertGreater(upper, expected_total)

    def test_automatic_breakdown_selects_contiguous_bins_from_start_stat(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            analysis.save = False
            result = analysis.run(
                Breakdown(
                    name="selected_bin",
                    stat="B_count",
                    bin_count=1,
                )
            )
            self.assertEqual(set(result.data["segment"]), {"B_count"})

            with self.assertRaisesRegex(
                AnalysisValidationError,
                "requests 2 bins, but only 1 remain",
            ):
                analysis.run(
                    Breakdown(
                        name="too_many_bins",
                        stat="B_count",
                        bin_count=2,
                    )
                )

    def test_breakdown_constructor_preserves_automatic_calls_and_validates_manual_mode(self):
        automatic = Breakdown("automatic", "A_count", "normalized", "workload")
        self.assertEqual(automatic.stat, "A_count")
        self.assertEqual(automatic.mode, "normalized")
        self.assertIsNone(automatic.components)

        ranged = Breakdown(name="ranged", stat="A_count", bin_count=2)
        self.assertEqual(ranged.bin_count, 2)

        manual = Breakdown(
            name="manual",
            components={"A": 'stat("A_count")'},
            mode="percent",
        )
        self.assertEqual(list(manual.components), ["A"])

        invalid_specs = [
            {"name": "neither"},
            {
                "name": "both",
                "stat": "A_count",
                "components": {"A": 'stat("A_count")'},
            },
            {"name": "empty", "components": {}},
            {"name": "blank-label", "components": {"   ": 'stat("A_count")'}},
            {
                "name": "manual-normalized",
                "components": {"A": 'stat("A_count")'},
                "mode": "normalized",
            },
            {"name": "automatic-percent", "stat": "A_count", "mode": "percent"},
            {
                "name": "manual-members",
                "components": {"A": 'stat("A_count")'},
                "members": ["A_count"],
            },
            {
                "name": "manual-bin-count",
                "components": {"A": 'stat("A_count")'},
                "bin_count": 1,
            },
            {
                "name": "members-and-bin-count",
                "stat": "A_count",
                "members": ["A_count"],
                "bin_count": 1,
            },
            {"name": "zero-bin-count", "stat": "A_count", "bin_count": 0},
            {"name": "boolean-bin-count", "stat": "A_count", "bin_count": True},
            {
                "name": "absolute-denominator",
                "components": {"A": 'stat("A_count")'},
                "denominator": 'stat("A_count")',
            },
        ]
        for kwargs in invalid_specs:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Breakdown(**kwargs)

    def test_manual_percent_branch_golden_and_zero_based_axis(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            analysis.save = False
            result = analysis.run(
                Breakdown(
                    name="branch_percent",
                    components=BRANCH_COMPONENTS,
                    denominator=BRANCH_DENOMINATOR,
                    mode="percent",
                    by="workload",
                )
            )
            baseline_w1 = result.data[
                (result.data["config"] == "baseline")
                & (result.data["workload"] == "suite/subsuite/w1")
            ]
            values = dict(zip(baseline_w1["segment"], baseline_w1["value"]))
            self.assertAlmostEqual(values["Correct"], 95.0)
            self.assertAlmostEqual(values["Recover @ Execute"], 4.5)
            self.assertAlmostEqual(values["Recover @ Decode"], 0.5)
            self.assertTrue(all(math.isclose(total, 100.0) for total in baseline_w1["total"]))
            mismatch = [
                warning
                for warning in result.warnings
                if warning["code"] == "manual_breakdown_denominator_mismatch"
            ]
            self.assertEqual(mismatch, [])
            lower, upper = result.plots["branch_percent"].axes[0].get_ylim()
            self.assertEqual(lower, 0.0)
            self.assertAlmostEqual(upper, 108.0)

    def test_manual_explicit_denominator_mismatch_warns_without_renormalizing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            spec = Breakdown(
                name="branch_coverage",
                components=BRANCH_COMPONENTS,
                denominator=f"1.1 * ({BRANCH_DENOMINATOR})",
                mode="percent",
            )
            result = analysis.run(spec)
            mismatch = [
                warning
                for warning in result.warnings
                if warning["code"] == "manual_breakdown_denominator_mismatch"
            ]
            self.assertEqual(len(mismatch), 4)
            self.assertAlmostEqual(mismatch[0]["percentage_total"], 100.0 / 1.1)
            totals = result.data.groupby(["workload", "config"])["value"].sum()
            for total in totals:
                self.assertAlmostEqual(float(total), 100.0 / 1.1)

            rerun = analysis.run(spec)
            rerun_mismatch = [
                warning
                for warning in rerun.warnings
                if warning["code"] == "manual_breakdown_denominator_mismatch"
            ]
            self.assertEqual(len(rerun_mismatch), 4)

    def test_manual_percent_subsuite_averages_workload_percentages(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            result = analysis.run(
                Breakdown(
                    name="branch_subsuite_percent",
                    components=BRANCH_COMPONENTS,
                    mode="percent",
                    by="subsuite",
                )
            )
            candidate = result.data[result.data["config"] == "candidate"]
            values = dict(zip(candidate["segment"], candidate["value"]))
            self.assertAlmostEqual(values["Correct"], 88.5)
            self.assertAlmostEqual(values["Recover @ Execute"], 11.0)
            self.assertAlmostEqual(values["Recover @ Decode"], 0.5)
            self.assertTrue(all(math.isclose(total, 100.0) for total in candidate["total"]))

    def test_manual_absolute_weighting_and_zero_total_subsuite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            result = analysis.run(
                Breakdown(
                    name="branch_absolute",
                    components=BRANCH_COMPONENTS,
                    mode="absolute",
                )
            )
            baseline_w1 = result.data[
                (result.data["config"] == "baseline")
                & (result.data["workload"] == "suite/subsuite/w1")
            ]
            values = dict(zip(baseline_w1["segment"], baseline_w1["value"]))
            self.assertAlmostEqual(values["Correct"], 2375.0)
            self.assertAlmostEqual(values["Recover @ Execute"], 112.5)
            self.assertAlmostEqual(values["Recover @ Decode"], 12.5)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root, zero_branch_w2=True)
            result = analysis.run(
                Breakdown(
                    name="zero_total_subsuite",
                    components=BRANCH_COMPONENTS,
                    mode="absolute",
                    by="subsuite",
                )
            )
            self.assertTrue((result.data["value"] == 0.0).all())
            self.assertTrue((result.data["total"] == 0.0).all())

            all_zero = analysis.run(
                Breakdown(
                    name="all_zero_subsuite",
                    components={"Zero": 'stat("A_count") - stat("A_count")'},
                    mode="absolute",
                    by="subsuite",
                )
            )
            self.assertTrue((all_zero.data["value"] == 0.0).all())
            self.assertTrue((all_zero.data["total"] == 0.0).all())

    def test_manual_breakdown_uses_one_common_simpoint_set_for_all_operands(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root, missing_branch_operand=True)
            result = analysis.run(
                Breakdown(
                    name="branch_common",
                    components=BRANCH_COMPONENTS,
                    mode="absolute",
                )
            )
            baseline_w1 = result.data[
                (result.data["config"] == "baseline")
                & (result.data["workload"] == "suite/subsuite/w1")
            ]
            values = dict(zip(baseline_w1["segment"], baseline_w1["value"]))
            self.assertAlmostEqual(values["Correct"], 950.0)
            self.assertAlmostEqual(values["Recover @ Execute"], 45.0)
            self.assertAlmostEqual(values["Recover @ Decode"], 5.0)
            self.assertTrue((baseline_w1["coverage"] == 0.25).all())
            partial = [
                warning for warning in result.warnings if warning["code"] == "partial_simpoints"
            ]
            self.assertEqual(len(partial), 1)

    def test_manual_breakdown_reports_formula_and_denominator_failures(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            with self.assertRaisesRegex(AnalysisValidationError, "at least one raw stat"):
                analysis.run(
                    Breakdown(
                        name="constant_only",
                        components={"constant": "1"},
                        mode="absolute",
                    )
                )
            with self.assertRaisesRegex(AnalysisValidationError, "not a raw collected row"):
                analysis.run(
                    Breakdown(
                        name="missing_stat",
                        components={"missing": 'stat("DOES_NOT_EXIST")'},
                        mode="absolute",
                    )
                )
            with self.assertRaisesRegex(MetricComputationError, "denominator"):
                analysis.run(
                    Breakdown(
                        name="zero_denominator",
                        components={"zero": 'stat("A_count") - stat("A_count")'},
                        mode="percent",
                    )
                )
            with self.assertRaisesRegex(MetricComputationError, "negative"):
                analysis.run(
                    Breakdown(
                        name="negative_component",
                        components={"negative": '-stat("A_count")'},
                        mode="absolute",
                    )
                )

    def test_inline_mode_skips_files_and_bar_limits_include_margin(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            analysis = self.make_analysis(root)
            analysis.save = False
            result = analysis.run(
                Bar(
                    name="inline_ipc",
                    metric=Metric(
                        "ipc",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                        mode="normalized",
                    ),
                )
            )

            values = result.data["value"].tolist()
            lower, upper = result.plots["inline_ipc"].axes[0].get_ylim()
            self.assertLess(lower, min(values))
            self.assertGreater(upper, max(values))
            self.assertGreater(lower, 0.0)
            self.assertEqual(result.files, {})
            self.assertFalse((root / "output").exists())


class TemplateTests(unittest.TestCase):
    def test_python_and_notebook_templates_include_manual_breakdown(self):
        repo_root = Path(__file__).resolve().parents[1]
        python_template = repo_root / "scarab_stats" / "scarab_analysis_template.py"
        notebook_template = repo_root / "scarab_stats" / "scarab_analysis_template.ipynb"
        compile(python_template.read_text(encoding="utf-8"), str(python_template), "exec")
        notebook = json.loads(notebook_template.read_text(encoding="utf-8"))
        notebook_source = "".join(
            "".join(cell.get("source", [])) for cell in notebook["cells"]
        )
        self.assertIn("components=MAIN_CBR_COMPONENTS", python_template.read_text(encoding="utf-8"))
        self.assertIn("components=MAIN_CBR_COMPONENTS", notebook_source)
        self.assertIn('mode="percent"', notebook_source)
        self.assertIn("bin_count=2", notebook_source)


class CollectorSidecarTests(unittest.TestCase):
    def test_runtime_stats_are_optional_for_legacy_simpoints(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            simpoint_dir = (
                root
                / "simulations"
                / "legacy_exp"
                / "baseline"
                / "suite"
                / "subsuite"
                / "workload"
                / "1"
            )
            simpoint_dir.mkdir(parents=True)
            for filename in stat_files:
                if filename != "crisp_runtime.stat.0.csv":
                    (simpoint_dir / filename).write_text("name,group,value\n", encoding="utf-8")

            self.assertTrue(
                stat_aggregator().sp_is_complete(
                    "suite",
                    "subsuite",
                    "workload",
                    "baseline",
                    1,
                    "legacy_exp",
                    f"{root}/simulations/",
                )
            )

    def test_collector_publishes_bound_schema_sidecar(self):
        # This integration fixture must not depend on a retired production workload.
        fixture_db = {"spec2017": {"rate_fp": {"fotonik3d": {
            "simulation": {"prioritized_mode": "memtrace", "memtrace": {"image_name": "test"}},
            "simpoints": [{"cluster_id": 36562, "segment_id": 0, "weight": 1.0}],
        }}}}
        patcher = mock.patch.object(utilities, "read_descriptor_from_json", return_value=fixture_db)
        patcher.start()
        self.addCleanup(patcher.stop)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            desc = {
                "descriptor_type": "simulation",
                "root_dir": str(root),
                "experiment": "sidecar_exp",
                "architecture": "test",
                "traces_dir": str(root / "traces"),
                "top_simpoint": False,
                "configurations": {"baseline": {}},
                "simulations": [
                    {
                        "suite": "spec2017",
                        "subsuite": "rate_fp",
                        "workload": "fotonik3d",
                        "cluster_id": 36562,
                        "simulation_type": "memtrace",
                        "warmup": None,
                    }
                ],
            }
            descriptor_path = root / "descriptor.json"
            descriptor_path.write_text(json.dumps(desc), encoding="utf-8")
            simpoint_dir = (
                root
                / "simulations"
                / "sidecar_exp"
                / "baseline"
                / "spec2017"
                / "rate_fp"
                / "fotonik3d"
                / "36562"
            )
            simpoint_dir.mkdir(parents=True)
            for filename in stat_files:
                content = "name,group,value\n"
                if filename == "core.stat.0.csv":
                    content += (
                        "Cumulative_Instructions,0,200\n"
                        "Cumulative_Cycles,0,100\n"
                        "Periodic_Instructions,0,200\n"
                        "Periodic_Cycles,0,100\n"
                    )
                (simpoint_dir / filename).write_text(content, encoding="utf-8")
            (simpoint_dir / "crisp_runtime.stat.0.csv").write_text(
                "Core,0,0\nCRISP_RUNTIME_TEST_count,0,17\n",
                encoding="utf-8",
            )
            (simpoint_dir / "ramulator.stat.out").write_text("", encoding="utf-8")

            output = root / "simulations" / "sidecar_exp" / "collected_stats.csv"
            written = stat_aggregator().write_experiment_csv_numpy(
                str(descriptor_path),
                str(output),
                postprocess=True,
                jobs=1,
            )
            self.assertEqual(written, str(output))
            sidecar = output.with_suffix(".schema.json")
            self.assertTrue(output.is_file())
            self.assertTrue(sidecar.is_file())
            schema = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(schema["csv_sha256"], utilities.sha256_file(output))
            self.assertIn("Periodic_Instructions", {row["name"] for row in schema["raw_stats"]})
            self.assertIn("CRISP_RUNTIME_TEST_count", {row["name"] for row in schema["raw_stats"]})
            self.assertIn("IPC", schema["derived_stats"])
            self.assertEqual(schema["columns"][0]["workload"], "fotonik3d")

            analysis = Analysis(descriptor_path, output_dir=root / "analysis")
            result = analysis.run(
                Bar(
                    name="ipc",
                    metric=Metric(
                        "IPC",
                        formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
                    ),
                )
            )
            self.assertAlmostEqual(float(result.data.iloc[0]["value"]), 2.0)
            self.assertNotIn("legacy_schema", {warning["code"] for warning in result.warnings})

            with output.open("a", encoding="utf-8") as handle:
                handle.write("\n")
            with self.assertRaisesRegex(AnalysisValidationError, "do not match"):
                Analysis(descriptor_path, output_dir=root / "stale-analysis")


class ReaggregateScriptTests(unittest.TestCase):
    def test_defaults_to_canonical_output_and_collection_semantics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            descriptor_path = root / "descriptor.json"
            descriptor_path.write_text(
                json.dumps(
                    {
                        "descriptor_type": "simulation",
                        "root_dir": str(root),
                        "experiment": "finished_exp",
                    }
                ),
                encoding="utf-8",
            )
            expected_output = root / "simulations" / "finished_exp" / "collected_stats.csv"

            with mock.patch("scarab_stats.stat_aggregator") as aggregator_factory:
                aggregator_factory.return_value.write_experiment_csv_numpy.return_value = str(
                    expected_output
                )
                self.assertEqual(reaggregate_main([str(descriptor_path), "--jobs", "3"]), 0)

            aggregator_factory.return_value.write_experiment_csv_numpy.assert_called_once_with(
                str(descriptor_path.resolve()),
                str(expected_output),
                postprocess=True,
                skip_incomplete=True,
                jobs=3,
            )


if __name__ == "__main__":
    unittest.main()
