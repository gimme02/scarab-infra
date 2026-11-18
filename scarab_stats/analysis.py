"""High-level, descriptor-driven analysis for collected Scarab statistics."""

from __future__ import annotations

import ast
import csv
import json
import math
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

import matplotlib


def _running_in_notebook() -> bool:
    try:
        from IPython import get_ipython
    except ImportError:
        return False
    shell = get_ipython()
    return shell is not None and shell.__class__.__name__ == "ZMQInteractiveShell"


if not os.environ.get("DISPLAY") and not _running_in_notebook():
    matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts import utilities


class AnalysisError(RuntimeError):
    """Base error for invalid analysis inputs or computations."""


class AnalysisValidationError(AnalysisError):
    pass


class MetricComputationError(AnalysisError):
    pass


@dataclass(frozen=True)
class Target:
    suite: str
    subsuite: Optional[str] = None
    workloads: Optional[Sequence[str]] = None

    def __post_init__(self):
        if not self.suite:
            raise ValueError("Target.suite must be non-empty.")
        if self.workloads is not None and isinstance(self.workloads, str):
            object.__setattr__(self, "workloads", (self.workloads,))
        elif self.workloads is not None:
            object.__setattr__(self, "workloads", tuple(self.workloads))


@dataclass(frozen=True)
class Metric:
    name: str
    stat: Optional[str] = None
    formula: Optional[str] = None
    mode: str = "absolute"

    def __post_init__(self):
        if not self.name:
            raise ValueError("Metric.name must be non-empty.")
        if (self.stat is None) == (self.formula is None):
            raise ValueError("Metric requires exactly one of stat or formula.")
        if self.mode not in ("absolute", "normalized"):
            raise ValueError("Metric.mode must be 'absolute' or 'normalized'.")


@dataclass(frozen=True)
class Bar:
    name: str
    metric: Metric
    by: str = "workload"
    title: Optional[str] = None
    y_label: Optional[str] = None
    colors: Optional[Sequence[str]] = None

    def __post_init__(self):
        _validate_plot_name(self.name)
        if self.by not in ("workload", "subsuite"):
            raise ValueError("Bar.by must be 'workload' or 'subsuite'.")


@dataclass(frozen=True)
class Breakdown:
    name: str
    stat: Optional[str] = None
    mode: str = "absolute"
    by: str = "workload"
    members: Optional[Sequence[str]] = None
    title: Optional[str] = None
    y_label: Optional[str] = None
    colors: Optional[Sequence[str]] = None
    components: Optional[Mapping[str, str]] = None
    denominator: Optional[str] = None
    bin_count: Optional[int] = None

    def __post_init__(self):
        _validate_plot_name(self.name)
        if self.by not in ("workload", "subsuite"):
            raise ValueError("Breakdown.by must be 'workload' or 'subsuite'.")

        automatic = self.stat is not None
        manual = self.components is not None
        if automatic == manual:
            raise ValueError("Breakdown requires exactly one of stat or components.")

        if automatic:
            if not isinstance(self.stat, str) or not self.stat.strip():
                raise ValueError("Breakdown.stat must contain a raw stat name.")
            if self.mode not in ("absolute", "normalized"):
                raise ValueError(
                    "Automatic Breakdown.mode must be 'absolute' or 'normalized'."
                )
            if self.denominator is not None:
                raise ValueError("Breakdown.denominator is only valid for manual percent mode.")
            if self.bin_count is not None:
                if isinstance(self.bin_count, bool) or not isinstance(self.bin_count, int):
                    raise ValueError("Breakdown.bin_count must be a positive integer.")
                if self.bin_count <= 0:
                    raise ValueError("Breakdown.bin_count must be a positive integer.")
                if self.members is not None:
                    raise ValueError("Breakdown.members and bin_count are mutually exclusive.")
            if self.members is not None:
                members = tuple(self.members)
                if len(members) != len(set(members)):
                    raise ValueError("Breakdown.members cannot contain duplicates.")
                object.__setattr__(self, "members", members)
            return

        if self.members is not None:
            raise ValueError("Breakdown.members is only valid with automatic stat mode.")
        if self.bin_count is not None:
            raise ValueError("Breakdown.bin_count is only valid with automatic stat mode.")
        if self.mode not in ("absolute", "percent"):
            raise ValueError("Manual Breakdown.mode must be 'absolute' or 'percent'.")
        if self.mode == "absolute" and self.denominator is not None:
            raise ValueError("Breakdown.denominator is only valid for manual percent mode.")
        if not isinstance(self.components, Mapping):
            raise ValueError("Breakdown.components must be a mapping of labels to formulas.")
        items = tuple(self.components.items())
        if not items:
            raise ValueError("Breakdown.components must not be empty.")
        for label, formula in items:
            if not isinstance(label, str) or not label.strip():
                raise ValueError("Breakdown component labels must contain non-whitespace text.")
            if not isinstance(formula, str) or not formula.strip():
                raise ValueError(
                    f"Breakdown component formula for {label!r} must contain non-whitespace text."
                )
        if self.denominator is not None and (
            not isinstance(self.denominator, str) or not self.denominator.strip()
        ):
            raise ValueError("Breakdown.denominator must contain a formula.")
        object.__setattr__(self, "components", MappingProxyType(dict(items)))


PlotSpec = Union[Bar, Breakdown]
WorkloadKey = Tuple[str, str, str]


@dataclass
class AnalysisResult:
    data: pd.DataFrame
    plots: Dict[str, object]
    files: Dict[str, Dict[str, str]]
    warnings: List[dict]


def _validate_plot_name(name: str) -> None:
    if not name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise ValueError("Plot name must be filename-safe and start with an alphanumeric character.")


def _bool_value(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "y")


def _float_value(value) -> float:
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return float("nan")
    return float(text)


def _geomean(values: Sequence[float], context: str) -> float:
    array = np.asarray(values, dtype=float)
    if not np.isfinite(array).all():
        raise MetricComputationError(f"Non-finite value in geometric mean for {context}.")
    if (array < 0).any():
        raise MetricComputationError(f"Negative value in geometric mean for {context}.")
    if (array == 0).any():
        return 0.0
    return float(np.exp(np.log(array).mean()))


class _Formula:
    _binary = {ast.Add, ast.Sub, ast.Mult, ast.Div}
    _unary = {ast.UAdd, ast.USub}

    def __init__(self, expression: str):
        self.expression = expression
        try:
            self.tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise AnalysisValidationError(f"Invalid metric formula at column {exc.offset}: {exc.msg}") from exc
        self.stats = []
        self._validate(self.tree)

    def _validate(self, node):
        if isinstance(node, ast.Expression):
            self._validate(node.body)
        elif isinstance(node, ast.BinOp) and type(node.op) in self._binary:
            self._validate(node.left)
            self._validate(node.right)
        elif isinstance(node, ast.UnaryOp) and type(node.op) in self._unary:
            self._validate(node.operand)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id != "stat":
                raise AnalysisValidationError("Formula calls may only use stat(\"raw name\").")
            if len(node.args) != 1 or node.keywords:
                raise AnalysisValidationError("stat() requires exactly one positional string argument.")
            argument = node.args[0]
            if not isinstance(argument, ast.Constant) or not isinstance(argument.value, str):
                raise AnalysisValidationError("stat() requires an exact raw stat name string.")
            if argument.value not in self.stats:
                self.stats.append(argument.value)
        else:
            location = getattr(node, "col_offset", 0)
            raise AnalysisValidationError(
                f"Unsupported formula token {type(node).__name__} at column {location}."
            )

    def evaluate(self, values: Mapping[str, float]) -> float:
        def visit(node):
            if isinstance(node, ast.Expression):
                return visit(node.body)
            if isinstance(node, ast.Constant):
                return float(node.value)
            if isinstance(node, ast.Call):
                return float(values[node.args[0].value])
            if isinstance(node, ast.UnaryOp):
                value = visit(node.operand)
                return value if isinstance(node.op, ast.UAdd) else -value
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise ZeroDivisionError("formula denominator is zero")
            return left / right

        result = float(visit(self.tree))
        if not math.isfinite(result):
            raise MetricComputationError(f"Formula produced non-finite value: {self.expression}")
        return result


class Analysis:
    """Descriptor-driven high-level analysis over collected_stats.csv."""

    RESULT_COLUMNS = [
        "plot",
        "kind",
        "by",
        "suite",
        "subsuite",
        "workload",
        "config",
        "baseline",
        "metric",
        "mode",
        "segment",
        "value",
        "total",
        "selected_weight_mass",
        "common_weight_mass",
        "coverage",
        "included_workloads",
        "expected_workloads",
    ]

    def __init__(
        self,
        descriptor,
        targets: Optional[Sequence[Target]] = None,
        baseline: Optional[str] = None,
        configs: Optional[Sequence[str]] = None,
        incomplete: str = "renormalize",
        name: Optional[str] = None,
        output_dir=None,
        save: bool = True,
    ):
        self.descriptor_path = Path(descriptor).expanduser().resolve()
        if not self.descriptor_path.is_file():
            raise AnalysisValidationError(f"Descriptor not found: {self.descriptor_path}")
        with self.descriptor_path.open("r", encoding="utf-8") as handle:
            self.descriptor = json.load(handle)
        if self.descriptor.get("descriptor_type") not in (None, "simulation"):
            raise AnalysisValidationError("Analysis only supports simulation descriptors.")

        descriptor_configs = list((self.descriptor.get("configurations") or {}).keys())
        if not descriptor_configs:
            raise AnalysisValidationError("Descriptor has no configurations.")
        self.baseline = baseline or descriptor_configs[0]
        self.configs = list(configs) if configs is not None else descriptor_configs
        if len(self.configs) != len(set(self.configs)):
            raise AnalysisValidationError("configs cannot contain duplicates.")
        unknown = [config for config in [self.baseline, *self.configs] if config not in descriptor_configs]
        if unknown:
            raise AnalysisValidationError(f"Unknown descriptor configuration: {unknown[0]}")
        if incomplete not in ("renormalize", "error"):
            raise AnalysisValidationError("incomplete must be 'renormalize' or 'error'.")
        self.incomplete = incomplete
        self.targets = tuple(targets) if targets is not None else None
        self.name = name or str(self.descriptor.get("experiment") or self.descriptor_path.stem)
        _validate_plot_name(self.name)
        self.save = bool(save)

        root_dir = Path(self.descriptor["root_dir"]).expanduser()
        experiment = self.descriptor["experiment"]
        self.experiment_dir = root_dir / "simulations" / experiment
        self.csv_path = self.experiment_dir / "collected_stats.csv"
        self.output_dir = Path(output_dir).expanduser() if output_dir else self.experiment_dir / "analysis" / self.name
        if not self.csv_path.is_file():
            raise AnalysisValidationError(
                f"Collected stats not found: {self.csv_path}. Run "
                f"./sci --collect-stats {self.descriptor_path}"
            )

        repo_root = Path(__file__).resolve().parent.parent
        db_name = "workloads_top_simp.json" if self.descriptor.get("top_simpoint") else "workloads_db.json"
        self.workload_db_path = repo_root / "workloads" / db_name
        self.workloads_data = utilities.read_descriptor_from_json(str(self.workload_db_path))
        self.planned_tasks = utilities.expand_simulation_tasks(self.descriptor, self.workloads_data)
        self._warnings: List[dict] = []
        self._load_schema()
        self._schema_warnings = list(self._warnings)
        self._resolve_workloads()

    def _load_schema(self) -> None:
        sidecar_path = self.csv_path.with_suffix(".schema.json")
        if sidecar_path.is_file():
            with sidecar_path.open("r", encoding="utf-8") as handle:
                schema = json.load(handle)
            if schema.get("schema_version") != 1:
                raise AnalysisValidationError(f"Unsupported stats schema version in {sidecar_path}.")
            csv_size = self.csv_path.stat().st_size
            csv_hash = utilities.sha256_file(self.csv_path)
            if csv_size != schema.get("csv_size") or csv_hash != schema.get("csv_sha256"):
                raise AnalysisValidationError(
                    f"Stats CSV and schema sidecar do not match. Re-run ./sci --collect-stats {self.descriptor_path}"
                )
            collected_configs = [entry["config"] for entry in schema["effective_plan"]["configs"]]
            effective_tasks = utilities.expand_simulation_tasks(
                self.descriptor, self.workloads_data, config_names=collected_configs
            )
            effective_plan = utilities.build_collection_plan(
                self.descriptor, self.workload_db_path, effective_tasks
            )
            if utilities.stable_json_sha256(effective_plan) != schema.get("effective_plan_sha256"):
                raise AnalysisValidationError(
                    f"Descriptor/workload plan changed since collection. Re-run "
                    f"./sci --collect-stats {self.descriptor_path}"
                )
            self.raw_groups = {entry["name"]: int(entry["group_id"]) for entry in schema["raw_stats"]}
            self.columns = list(schema["columns"])
            self.legacy_schema = False
        else:
            self.raw_groups, self.columns = self._load_legacy_schema()
            self.legacy_schema = True
            self._warnings.append(
                {
                    "code": "legacy_schema",
                    "plot": None,
                    "workload": None,
                    "configs": [],
                    "missing_cluster_ids": [],
                    "selected_weight_mass": None,
                    "common_weight_mass": None,
                    "coverage": None,
                    "message": "CSV has no provenance sidecar; raw/derived boundary was inferred.",
                }
            )

        collected = []
        for column in self.columns:
            config = column.get("config")
            if config not in collected:
                collected.append(config)
        missing_configs = [config for config in set([self.baseline, *self.configs]) if config not in collected]
        if missing_configs:
            collect_subset = (self.descriptor.get("collect_stats") or {}).get("configs")
            extra = ""
            if collect_subset:
                extra = " Expand/remove descriptor collect_stats.configs and recollect, or select only collected configs."
            raise AnalysisValidationError(
                f"Configurations missing from collected_stats.csv: {', '.join(sorted(missing_configs))}.{extra}"
            )

        self.column_lookup = {}
        for index, column in enumerate(self.columns):
            key = (
                column["config"],
                (column["suite"], column["subsuite"], column["workload"]),
                str(column["cluster_id"]),
            )
            if key in self.column_lookup:
                raise AnalysisValidationError(f"Duplicate collected CSV column identity: {key}")
            self.column_lookup[key] = index

    def _load_legacy_schema(self):
        metadata_names = {
            "Experiment",
            "Architecture",
            "Configuration",
            "Workload",
            "Segment Id",
            "Cluster Id",
            "Weight",
            "Collect Failed",
        }
        rows = []
        metadata = {}
        with self.csv_path.open("r", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            for row in reader:
                if not row:
                    continue
                name = row[0]
                rows.append((name, int(float(row[2] or 0))))
                if name in metadata_names:
                    metadata[name] = row[3:]

        names = [name for name, _ in rows]
        boundary = len(rows)
        for index in range(len(names) - 1):
            if names[index:index + 2] == ["IPC_total", "IPC"]:
                boundary = index
                break
        raw_groups = {
            name: group
            for name, group in rows[:boundary]
            if name not in metadata_names
        }
        required_meta = ["Configuration", "Workload", "Cluster Id", "Weight"]
        missing = [name for name in required_meta if name not in metadata]
        if missing:
            raise AnalysisValidationError(f"Legacy CSV lacks metadata row: {missing[0]}")

        canonical_to_public = {}
        for public in self.descriptor["configurations"]:
            canonical = utilities.canonicalize_config_name(public)
            if canonical in canonical_to_public and canonical_to_public[canonical] != public:
                raise AnalysisValidationError(f"Configuration canonicalization collision at '{canonical}'.")
            canonical_to_public[canonical] = public

        planned_lookup = {
            (
                task["csv_config"],
                f"{task['suite']}/{task['subsuite']}/{task['workload']}",
                task["cluster_id"],
            ): task
            for task in self.planned_tasks
        }
        columns = []
        count = len(header) - 3
        for index in range(count):
            csv_config = metadata["Configuration"][index]
            workload_path = metadata["Workload"][index]
            cluster_id = str(metadata["Cluster Id"][index])
            task = planned_lookup.get((csv_config, workload_path, cluster_id))
            if task is None:
                raise AnalysisValidationError(
                    f"Cannot match legacy CSV column {csv_config} {workload_path} {cluster_id} to descriptor tasks."
                )
            columns.append(
                {
                    **task,
                    "column_index": index,
                    "label": header[index + 3],
                    "weight": float(metadata["Weight"][index]),
                    "collect_failed": _bool_value(metadata.get("Collect Failed", [False] * count)[index]),
                }
            )
        return raw_groups, columns

    def _resolve_workloads(self) -> None:
        ordered = []
        expected = {}
        for task in self.planned_tasks:
            key = (task["suite"], task["subsuite"], task["workload"])
            expected.setdefault(key, {})[task["cluster_id"]] = task["weight"]
            if key not in ordered:
                ordered.append(key)

        if self.targets is None:
            selected = ordered
        else:
            selected_set = set()
            for target in self.targets:
                scope = [
                    key for key in ordered
                    if key[0] == target.suite and (target.subsuite is None or key[1] == target.subsuite)
                ]
                if not scope:
                    raise AnalysisValidationError(
                        f"Target matches no descriptor workloads: {target.suite}/{target.subsuite or '*'}"
                    )
                if target.workloads is None:
                    selected_set.update(scope)
                    continue
                for requested in target.workloads:
                    matches = [key for key in scope if key[2] == requested or "/".join(key) == requested]
                    if len(matches) != 1:
                        candidates = ", ".join("/".join(key) for key in scope)
                        if not matches:
                            raise AnalysisValidationError(
                                f"Unknown workload '{requested}' in target; candidates: {candidates}"
                            )
                        raise AnalysisValidationError(
                            f"Ambiguous workload '{requested}'; use one of: {candidates}"
                        )
                    selected_set.add(matches[0])
            selected = [key for key in ordered if key in selected_set]
        self.workloads = selected
        self.expected_clusters = {key: expected[key] for key in selected}

    def _read_stat_rows(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        requested = set(names)
        missing = requested - set(self.raw_groups)
        if missing:
            raise AnalysisValidationError(
                f"Stat is not a raw collected row: {sorted(missing)[0]}. "
                "Use raw operands instead of generated IPC/group/pct rows."
            )
        result = {}
        with self.csv_path.open("r", newline="") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            for row in reader:
                if not row or row[0] not in requested:
                    continue
                if row[0] in result:
                    raise AnalysisValidationError(f"Duplicate stat row in CSV: {row[0]}")
                result[row[0]] = np.asarray([_float_value(value) for value in row[3:]], dtype=float)
        missing_rows = requested - set(result)
        if missing_rows:
            raise AnalysisValidationError(f"Requested stat row missing from CSV: {sorted(missing_rows)[0]}")
        return result

    def _metric_formula(self, metric: Metric) -> Tuple[List[str], Optional[_Formula]]:
        if metric.stat is not None:
            return [metric.stat], None
        formula = _Formula(metric.formula or "")
        return list(formula.stats), formula

    def _aggregate_operands(
        self,
        plot_name: str,
        workload: WorkloadKey,
        configs: Sequence[str],
        operands: Sequence[str],
        rows: Mapping[str, np.ndarray],
    ):
        expected = self.expected_clusters[workload]
        common = []
        missing_clusters = []
        affected_configs = set()
        for cluster_id in expected:
            present = True
            for config in configs:
                column_index = self.column_lookup.get((config, workload, str(cluster_id)))
                if column_index is None:
                    present = False
                    affected_configs.add(config)
                    continue
                if self.columns[column_index].get("collect_failed"):
                    present = False
                    affected_configs.add(config)
                    continue
                for operand in operands:
                    value = rows[operand][column_index]
                    if math.isinf(value):
                        raise MetricComputationError(
                            f"Infinite value for {operand}, {config}, {'/'.join(workload)}, cluster {cluster_id}."
                        )
                    if math.isnan(value):
                        present = False
                        affected_configs.add(config)
            if present:
                common.append(cluster_id)
            else:
                missing_clusters.append(cluster_id)

        selected_mass = float(sum(expected.values()))
        common_mass = float(sum(expected[cluster] for cluster in common))
        if common_mass <= 0:
            raise MetricComputationError(
                f"No common simpoints for plot '{plot_name}', workload {'/'.join(workload)}."
            )
        coverage = common_mass / selected_mass
        if coverage < 1.0 - 1e-9:
            warning = {
                "code": "partial_simpoints",
                "plot": plot_name,
                "workload": "/".join(workload),
                "configs": sorted(affected_configs),
                "missing_cluster_ids": list(missing_clusters),
                "selected_weight_mass": selected_mass,
                "common_weight_mass": common_mass,
                "coverage": coverage,
                "message": (
                    f"Renormalized {'/'.join(workload)} over common simpoints "
                    f"({coverage:.2%} selected weight coverage)."
                ),
            }
            if self.incomplete == "error":
                raise MetricComputationError(warning["message"])
            self._warnings.append(warning)

        aggregates = {}
        for config in configs:
            values = {}
            for operand in operands:
                weighted = 0.0
                for cluster in common:
                    index = self.column_lookup[(config, workload, str(cluster))]
                    weighted += expected[cluster] * float(rows[operand][index])
                values[operand] = weighted / common_mass
            aggregates[config] = values
        return aggregates, selected_mass, common_mass, coverage

    def _base_row(self, plot, kind, workload, config, metric, mode, coverage):
        selected_mass, common_mass, coverage_value = coverage
        return {
            "plot": plot,
            "kind": kind,
            "by": "workload",
            "suite": workload[0],
            "subsuite": workload[1],
            "workload": "/".join(workload),
            "config": config,
            "baseline": self.baseline,
            "metric": metric,
            "mode": mode,
            "segment": None,
            "value": None,
            "total": None,
            "selected_weight_mass": selected_mass,
            "common_weight_mass": common_mass,
            "coverage": coverage_value,
            "included_workloads": 1,
            "expected_workloads": 1,
        }

    def _compute_bar(self, spec: Bar, loaded_rows):
        operands, formula = self._metric_formula(spec.metric)
        required_configs = list(self.configs)
        if spec.metric.mode == "normalized" and self.baseline not in required_configs:
            required_configs.append(self.baseline)
        workload_rows = []
        for workload in self.workloads:
            aggregates, selected_mass, common_mass, coverage = self._aggregate_operands(
                spec.name, workload, required_configs, operands, loaded_rows
            )
            metric_values = {}
            for config in required_configs:
                if formula is None:
                    value = aggregates[config][operands[0]]
                else:
                    try:
                        value = formula.evaluate(aggregates[config])
                    except (ZeroDivisionError, KeyError) as exc:
                        raise MetricComputationError(
                            f"Metric '{spec.metric.name}' failed for {config}, {'/'.join(workload)}: {exc}"
                        ) from exc
                if not math.isfinite(value):
                    raise MetricComputationError(
                        f"Metric '{spec.metric.name}' is non-finite for {config}, {'/'.join(workload)}."
                    )
                metric_values[config] = value
            baseline_value = metric_values[self.baseline]
            if spec.metric.mode == "normalized" and baseline_value == 0:
                raise MetricComputationError(
                    f"Normalized metric '{spec.metric.name}' has zero baseline for {'/'.join(workload)}."
                )
            for config in self.configs:
                value = metric_values[config]
                if spec.metric.mode == "normalized":
                    value /= baseline_value
                row = self._base_row(
                    spec.name,
                    "bar",
                    workload,
                    config,
                    spec.metric.name,
                    spec.metric.mode,
                    (selected_mass, common_mass, coverage),
                )
                row["value"] = row["total"] = float(value)
                workload_rows.append(row)

        if spec.by == "workload":
            frame = pd.DataFrame(workload_rows, columns=self.RESULT_COLUMNS)
        else:
            frame = self._collapse_bar_subsuites(spec, workload_rows)
        return frame, self._render_bar(spec, frame)

    def _collapse_bar_subsuites(self, spec: Bar, rows: List[dict]) -> pd.DataFrame:
        result = []
        by_key = {}
        for row in rows:
            by_key.setdefault((row["suite"], row["subsuite"], row["config"]), []).append(row)
        for (suite, subsuite, config), group in by_key.items():
            value = _geomean([row["value"] for row in group], f"{suite}/{subsuite}/{config}")
            selected_mass = sum(row["selected_weight_mass"] for row in group)
            common_mass = sum(row["common_weight_mass"] for row in group)
            result.append(
                {
                    **group[0],
                    "by": "subsuite",
                    "workload": None,
                    "value": value,
                    "total": value,
                    "selected_weight_mass": selected_mass,
                    "common_weight_mass": common_mass,
                    "coverage": common_mass / selected_mass,
                    "included_workloads": len(group),
                    "expected_workloads": len(group),
                }
            )
        return pd.DataFrame(result, columns=self.RESULT_COLUMNS)

    def _breakdown_members(self, spec: Breakdown) -> List[str]:
        if spec.stat is None:
            raise AnalysisValidationError("Automatic breakdown requires a representative stat.")
        if spec.stat not in self.raw_groups:
            raise AnalysisValidationError(f"Breakdown stat is not a raw stat: {spec.stat}")
        group = self.raw_groups[spec.stat]
        if group <= 0:
            raise AnalysisValidationError(f"Breakdown stat must have a positive distribution group: {spec.stat}")
        if spec.stat.endswith("_total_count"):
            suffix = "_total_count"
        elif spec.stat.endswith("_count"):
            suffix = "_count"
        else:
            raise AnalysisValidationError("Breakdown representative must end in _count or _total_count.")
        if suffix == "_total_count":
            available = [
                name for name, group_id in self.raw_groups.items()
                if group_id == group and name.endswith("_total_count")
            ]
        else:
            available = [
                name for name, group_id in self.raw_groups.items()
                if group_id == group
                and name.endswith("_count")
                and not name.endswith("_total_count")
            ]
        if spec.members is None and spec.bin_count is None:
            return available
        if spec.bin_count is not None:
            start = available.index(spec.stat)
            end = start + spec.bin_count
            if end > len(available):
                remaining = len(available) - start
                raise AnalysisValidationError(
                    f"Breakdown bin range starting at '{spec.stat}' requests "
                    f"{spec.bin_count} bins, but only {remaining} remain in "
                    f"group {group}/{suffix}."
                )
            return available[start:end]
        invalid = [name for name in spec.members if name not in available]
        if invalid:
            raise AnalysisValidationError(
                f"Breakdown member '{invalid[0]}' is outside group {group}/{suffix}."
            )
        return list(spec.members)

    def _manual_breakdown_formulas(self, spec: Breakdown):
        if spec.components is None:
            raise AnalysisValidationError("Manual breakdown requires components.")
        components = [
            (label, expression, _Formula(expression))
            for label, expression in spec.components.items()
        ]
        denominator = _Formula(spec.denominator) if spec.denominator is not None else None
        operands = []
        for _, _, formula in components:
            for stat in formula.stats:
                if stat not in operands:
                    operands.append(stat)
        if denominator is not None:
            for stat in denominator.stats:
                if stat not in operands:
                    operands.append(stat)
        if not operands:
            raise AnalysisValidationError(
                f"Manual breakdown '{spec.name}' must reference at least one raw stat."
            )
        return components, denominator, operands

    def _breakdown_operands(self, spec: Breakdown) -> List[str]:
        if spec.stat is not None:
            return self._breakdown_members(spec)
        _, _, operands = self._manual_breakdown_formulas(spec)
        return operands

    def _compute_automatic_breakdown(self, spec: Breakdown, loaded_rows):
        members = self._breakdown_members(spec)
        required_configs = list(self.configs)
        if spec.mode == "normalized" and self.baseline not in required_configs:
            required_configs.append(self.baseline)
        workload_data = {}
        coverage_by_workload = {}
        for workload in self.workloads:
            aggregates, selected_mass, common_mass, coverage = self._aggregate_operands(
                spec.name, workload, required_configs, members, loaded_rows
            )
            for config in required_configs:
                values = np.asarray([aggregates[config][member] for member in members], dtype=float)
                if not np.isfinite(values).all() or (values < 0).any():
                    raise MetricComputationError(
                        f"Breakdown has negative/non-finite component for {config}, {'/'.join(workload)}."
                    )
                workload_data[(workload, config)] = values
            coverage_by_workload[workload] = (selected_mass, common_mass, coverage)

        rows = []
        if spec.by == "workload":
            for workload in self.workloads:
                baseline_total = float(workload_data[(workload, self.baseline)].sum())
                if spec.mode == "normalized" and baseline_total == 0:
                    raise MetricComputationError(
                        f"Normalized breakdown has zero baseline total for {'/'.join(workload)}."
                    )
                for config in self.configs:
                    values = workload_data[(workload, config)].copy()
                    if spec.mode == "normalized":
                        values /= baseline_total
                    total = float(values.sum())
                    for member, value in zip(members, values):
                        row = self._base_row(
                            spec.name,
                            "breakdown",
                            workload,
                            config,
                            spec.stat,
                            spec.mode,
                            coverage_by_workload[workload],
                        )
                        row["segment"] = member
                        row["value"] = float(value)
                        row["total"] = total
                        rows.append(row)
        else:
            subsuites = []
            for workload in self.workloads:
                key = workload[:2]
                if key not in subsuites:
                    subsuites.append(key)
            for suite, subsuite in subsuites:
                workloads = [workload for workload in self.workloads if workload[:2] == (suite, subsuite)]
                for config in self.configs:
                    totals = []
                    shares = []
                    for workload in workloads:
                        values = workload_data[(workload, config)]
                        total = float(values.sum())
                        if spec.mode == "normalized":
                            baseline_total = float(workload_data[(workload, self.baseline)].sum())
                            if baseline_total == 0:
                                raise MetricComputationError(
                                    f"Normalized breakdown has zero baseline total for {'/'.join(workload)}."
                                )
                            totals.append(total / baseline_total)
                        else:
                            totals.append(total)
                        if total > 0:
                            shares.append(values / total)
                    subsuite_total = _geomean(totals, f"{suite}/{subsuite}/{config}")
                    if subsuite_total == 0 or not shares:
                        mixed = np.zeros(len(members), dtype=float)
                    else:
                        composition = np.mean(np.stack(shares), axis=0)
                        composition /= composition.sum()
                        mixed = composition * subsuite_total
                    selected_mass = sum(coverage_by_workload[w][0] for w in workloads)
                    common_mass = sum(coverage_by_workload[w][1] for w in workloads)
                    for member, value in zip(members, mixed):
                        rows.append(
                            {
                                "plot": spec.name,
                                "kind": "breakdown",
                                "by": "subsuite",
                                "suite": suite,
                                "subsuite": subsuite,
                                "workload": None,
                                "config": config,
                                "baseline": self.baseline,
                                "metric": spec.stat,
                                "mode": spec.mode,
                                "segment": member,
                                "value": float(value),
                                "total": float(subsuite_total),
                                "selected_weight_mass": selected_mass,
                                "common_weight_mass": common_mass,
                                "coverage": common_mass / selected_mass,
                                "included_workloads": len(workloads),
                                "expected_workloads": len(workloads),
                            }
                        )
        frame = pd.DataFrame(rows, columns=self.RESULT_COLUMNS)
        return frame, self._render_breakdown(spec, frame)

    def _evaluate_manual_breakdown_formula(
        self,
        spec: Breakdown,
        role: str,
        expression: str,
        formula: _Formula,
        values: Mapping[str, float],
        workload: WorkloadKey,
        config: str,
    ) -> float:
        try:
            result = formula.evaluate(values)
        except (ArithmeticError, KeyError, MetricComputationError) as exc:
            raise MetricComputationError(
                f"Manual breakdown '{spec.name}' {role} failed for {config}, "
                f"{'/'.join(workload)} with formula {expression!r}: {exc}"
            ) from exc
        if not math.isfinite(result):
            raise MetricComputationError(
                f"Manual breakdown '{spec.name}' {role} is non-finite for "
                f"{config}, {'/'.join(workload)} with formula {expression!r}."
            )
        return float(result)

    def _compute_manual_breakdown(self, spec: Breakdown, loaded_rows):
        components, denominator_formula, operands = self._manual_breakdown_formulas(spec)
        labels = [label for label, _, _ in components]
        workload_data = {}
        coverage_by_workload = {}

        for workload in self.workloads:
            aggregates, selected_mass, common_mass, coverage = self._aggregate_operands(
                spec.name, workload, self.configs, operands, loaded_rows
            )
            coverage_by_workload[workload] = (selected_mass, common_mass, coverage)
            for config in self.configs:
                values = []
                for label, expression, formula in components:
                    value = self._evaluate_manual_breakdown_formula(
                        spec,
                        f"component {label!r}",
                        expression,
                        formula,
                        aggregates[config],
                        workload,
                        config,
                    )
                    if value < 0:
                        raise MetricComputationError(
                            f"Manual breakdown '{spec.name}' component {label!r} is negative "
                            f"for {config}, {'/'.join(workload)}."
                        )
                    values.append(value)

                rendered = np.asarray(values, dtype=float)
                if spec.mode == "percent":
                    component_sum = float(rendered.sum())
                    if denominator_formula is None:
                        denominator = component_sum
                    else:
                        denominator = self._evaluate_manual_breakdown_formula(
                            spec,
                            "denominator",
                            spec.denominator or "",
                            denominator_formula,
                            aggregates[config],
                            workload,
                            config,
                        )
                    if not math.isfinite(denominator) or denominator <= 0:
                        raise MetricComputationError(
                            f"Manual breakdown '{spec.name}' denominator must be finite and "
                            f"positive for {config}, {'/'.join(workload)}; got {denominator}."
                        )
                    rendered = rendered / denominator * 100.0
                    percentage_total = float(rendered.sum())
                    if denominator_formula is not None:
                        tolerance = max(1e-9, abs(denominator) * 1e-9)
                        if abs(component_sum - denominator) > tolerance:
                            self._warnings.append(
                                {
                                    "code": "manual_breakdown_denominator_mismatch",
                                    "plot": spec.name,
                                    "workload": "/".join(workload),
                                    "config": config,
                                    "component_sum": component_sum,
                                    "denominator": denominator,
                                    "percentage_total": percentage_total,
                                    "message": (
                                        f"Manual breakdown '{spec.name}' components cover "
                                        f"{percentage_total:.6g}% of the explicit denominator "
                                        f"for {config}, {'/'.join(workload)}."
                                    ),
                                }
                            )
                workload_data[(workload, config)] = rendered

        rows = []
        if spec.by == "workload":
            for workload in self.workloads:
                for config in self.configs:
                    values = workload_data[(workload, config)]
                    total = float(values.sum())
                    for label, value in zip(labels, values):
                        row = self._base_row(
                            spec.name,
                            "breakdown",
                            workload,
                            config,
                            spec.name,
                            spec.mode,
                            coverage_by_workload[workload],
                        )
                        row["segment"] = label
                        row["value"] = float(value)
                        row["total"] = total
                        rows.append(row)
        else:
            subsuites = []
            for workload in self.workloads:
                key = workload[:2]
                if key not in subsuites:
                    subsuites.append(key)
            for suite, subsuite in subsuites:
                workloads = [
                    workload
                    for workload in self.workloads
                    if workload[:2] == (suite, subsuite)
                ]
                for config in self.configs:
                    vectors = [workload_data[(workload, config)] for workload in workloads]
                    if spec.mode == "percent":
                        mixed = np.mean(np.stack(vectors), axis=0)
                        subsuite_total = float(mixed.sum())
                    else:
                        totals = [float(values.sum()) for values in vectors]
                        shares = [
                            values / total
                            for values, total in zip(vectors, totals)
                            if total > 0
                        ]
                        subsuite_total = _geomean(
                            totals, f"{suite}/{subsuite}/{config}"
                        )
                        if subsuite_total == 0 or not shares:
                            mixed = np.zeros(len(labels), dtype=float)
                        else:
                            composition = np.mean(np.stack(shares), axis=0)
                            composition /= composition.sum()
                            mixed = composition * subsuite_total

                    selected_mass = sum(coverage_by_workload[w][0] for w in workloads)
                    common_mass = sum(coverage_by_workload[w][1] for w in workloads)
                    for label, value in zip(labels, mixed):
                        rows.append(
                            {
                                "plot": spec.name,
                                "kind": "breakdown",
                                "by": "subsuite",
                                "suite": suite,
                                "subsuite": subsuite,
                                "workload": None,
                                "config": config,
                                "baseline": self.baseline,
                                "metric": spec.name,
                                "mode": spec.mode,
                                "segment": label,
                                "value": float(value),
                                "total": float(subsuite_total),
                                "selected_weight_mass": selected_mass,
                                "common_weight_mass": common_mass,
                                "coverage": common_mass / selected_mass,
                                "included_workloads": len(workloads),
                                "expected_workloads": len(workloads),
                            }
                        )

        frame = pd.DataFrame(rows, columns=self.RESULT_COLUMNS)
        return frame, self._render_breakdown(spec, frame)

    def _compute_breakdown(self, spec: Breakdown, loaded_rows):
        if spec.stat is not None:
            return self._compute_automatic_breakdown(spec, loaded_rows)
        return self._compute_manual_breakdown(spec, loaded_rows)

    def _entity_keys(self, frame: pd.DataFrame, by: str):
        values = []
        if by == "workload":
            iterator = frame["workload"]
        else:
            iterator = zip(frame["suite"], frame["subsuite"])
        for value in iterator:
            if value not in values:
                values.append(value)
        return values

    @staticmethod
    def _entity_mask(frame: pd.DataFrame, by: str, entity):
        if by == "workload":
            return frame["workload"] == entity
        return (frame["suite"] == entity[0]) & (frame["subsuite"] == entity[1])

    @staticmethod
    def _entity_label(by: str, entity) -> str:
        return entity if by == "workload" else f"{entity[0]}/{entity[1]}"

    @staticmethod
    def _set_auto_y_limits(axis, values: Sequence[float], margin_ratio: float = 0.08) -> None:
        """Fit the y-axis to finite bar values with symmetric visual margin."""
        finite = np.asarray(values, dtype=float)
        finite = finite[np.isfinite(finite)]
        if finite.size == 0:
            return
        minimum = float(finite.min())
        maximum = float(finite.max())
        span = maximum - minimum
        if span == 0:
            margin = max(abs(minimum), 1.0) * margin_ratio
        else:
            margin = span * margin_ratio
        axis.set_ylim(minimum - margin, maximum + margin)

    def _render_bar(self, spec: Bar, frame: pd.DataFrame):
        entities = self._entity_keys(frame, spec.by)
        figure, axis = plt.subplots(figsize=(max(7, len(entities) * 0.7), 5))
        width = min(0.8 / max(1, len(self.configs)), 0.3)
        positions = np.arange(len(entities), dtype=float)
        colors = list(spec.colors) if spec.colors else list(plt.get_cmap("tab10").colors)
        plotted_values = []
        for index, config in enumerate(self.configs):
            values = []
            for entity in entities:
                selected = frame[self._entity_mask(frame, spec.by, entity) & (frame["config"] == config)]
                values.append(float(selected.iloc[0]["value"]))
            plotted_values.extend(values)
            offset = (index - (len(self.configs) - 1) / 2.0) * width
            axis.bar(positions + offset, values, width=width, label=config, color=colors[index % len(colors)])
        axis.set_xticks(positions)
        axis.set_xticklabels([self._entity_label(spec.by, entity) for entity in entities], rotation=30, ha="right")
        axis.set_xlabel("Workloads" if spec.by == "workload" else "Subsuites")
        axis.set_ylabel(spec.y_label or spec.metric.name)
        axis.set_title(spec.title or spec.name)
        self._set_auto_y_limits(axis, plotted_values)
        axis.grid(axis="y", alpha=0.3)
        axis.legend(loc="center left", bbox_to_anchor=(1.0, 0.5))
        figure.tight_layout()
        return figure

    def _render_breakdown(self, spec: Breakdown, frame: pd.DataFrame):
        entities = self._entity_keys(frame, spec.by)
        members = list(dict.fromkeys(frame["segment"].tolist()))
        figure, axis = plt.subplots(figsize=(max(8, len(entities) * 0.9), 6))
        width = min(0.8 / max(1, len(self.configs)), 0.3)
        positions = np.arange(len(entities), dtype=float)
        colors = list(spec.colors) if spec.colors else list(plt.get_cmap("tab20").colors)
        hatches = ["", "//", "\\\\", "xx", "..", "++"]
        plotted_totals = []
        for config_index, config in enumerate(self.configs):
            bottom = np.zeros(len(entities), dtype=float)
            offset = (config_index - (len(self.configs) - 1) / 2.0) * width
            for member_index, member in enumerate(members):
                values = []
                for entity in entities:
                    selected = frame[
                        self._entity_mask(frame, spec.by, entity)
                        & (frame["config"] == config)
                        & (frame["segment"] == member)
                    ]
                    values.append(float(selected.iloc[0]["value"]))
                label = member if config_index == 0 else None
                axis.bar(
                    positions + offset,
                    values,
                    width=width,
                    bottom=bottom,
                    color=colors[member_index % len(colors)],
                    edgecolor="black",
                    hatch=hatches[config_index % len(hatches)],
                    label=label,
                )
                bottom += np.asarray(values)
            plotted_totals.extend(bottom.tolist())
        axis.set_xticks(positions)
        axis.set_xticklabels([self._entity_label(spec.by, entity) for entity in entities], rotation=30, ha="right")
        axis.set_xlabel("Workloads" if spec.by == "workload" else "Subsuites")
        if spec.y_label is not None:
            y_label = spec.y_label
        elif spec.stat is not None:
            y_label = spec.stat
        elif spec.mode == "percent":
            y_label = "Percent of denominator"
        else:
            y_label = spec.name
        axis.set_ylabel(y_label)
        axis.set_title(spec.title or spec.name)
        finite_totals = np.asarray(plotted_totals, dtype=float)
        finite_totals = finite_totals[np.isfinite(finite_totals)]
        maximum = float(finite_totals.max()) if finite_totals.size else 0.0
        axis.set_ylim(0.0, maximum * 1.08 if maximum > 0 else 1.0)
        axis.grid(axis="y", alpha=0.3)
        axis.legend(loc="center left", bbox_to_anchor=(1.0, 0.5))
        figure.tight_layout()
        return figure

    def _publish(self, frames, figures):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        old_manifest_path = self.output_dir / "manifest.json"
        old_files = []
        if old_manifest_path.is_file():
            try:
                old_files = json.loads(old_manifest_path.read_text(encoding="utf-8")).get("files", [])
            except (OSError, json.JSONDecodeError):
                old_files = []

        published = []
        files = {}
        for name, frame in frames.items():
            csv_path = self.output_dir / f"{name}.csv"
            png_path = self.output_dir / f"{name}.png"
            csv_tmp = self.output_dir / f".{name}.csv.tmp-{os.getpid()}"
            png_tmp = self.output_dir / f".{name}.png.tmp-{os.getpid()}"
            frame.to_csv(csv_tmp, index=False)
            figures[name].savefig(png_tmp, format="png", bbox_inches="tight")
            os.replace(csv_tmp, csv_path)
            os.replace(png_tmp, png_path)
            published.extend([csv_path.name, png_path.name])
            files[name] = {"csv": str(csv_path), "png": str(png_path)}

        for stale in old_files:
            if stale in published or Path(stale).name != stale:
                continue
            candidate = self.output_dir / stale
            if candidate.is_file():
                candidate.unlink()

        manifest = {
            "descriptor": str(self.descriptor_path),
            "baseline": self.baseline,
            "configs": self.configs,
            "files": published,
            "warnings": self._warnings,
        }
        manifest_tmp = self.output_dir / f".manifest.json.tmp-{os.getpid()}"
        manifest_tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(manifest_tmp, old_manifest_path)
        return files

    def _branch_oracle_enabled(self, config: str) -> bool:
        params = self.descriptor["configurations"][config].get("params", "")
        tokens = shlex.split(params)
        options = {}
        for index, token in enumerate(tokens):
            if not token.startswith("--"):
                continue
            if "=" in token:
                name, value = token.split("=", 1)
                options[name] = value
            elif index + 1 < len(tokens):
                options[token] = tokens[index + 1]
        return (
            _bool_value(options.get("--crisp_branch_oracle_enable", "0"))
            and options.get("--crisp_mode") in ("2", "4")
        )

    def run(self, *plots: PlotSpec) -> AnalysisResult:
        if not plots:
            raise AnalysisValidationError("Analysis.run requires at least one plot.")
        # Warnings describe this run. Keep persistent schema warnings, but do
        # not leak partial-coverage warnings from an earlier run invocation.
        self._warnings = list(self._schema_warnings)
        names = [plot.name for plot in plots]
        if len(names) != len(set(names)):
            raise AnalysisValidationError("Plot names must be unique within one run.")

        required_stats = set()
        for plot in plots:
            if isinstance(plot, Bar):
                operands, _ = self._metric_formula(plot.metric)
            elif isinstance(plot, Breakdown):
                operands = self._breakdown_operands(plot)
            else:
                raise AnalysisValidationError(f"Unsupported plot type: {type(plot).__name__}")
            required_stats.update(operands)

            if any(
                re.fullmatch(
                    r"CRISP_BRANCH_(?:CANDIDATES|TP|FP|FN|TN)_ORACLE_count",
                    operand,
                )
                for operand in operands
            ):
                selected_configs = set(self.configs)
                if isinstance(plot, Bar) and plot.metric.mode == "normalized":
                    selected_configs.add(self.baseline)
                unavailable = sorted(
                    config for config in selected_configs
                    if not self._branch_oracle_enabled(config)
                )
                if unavailable:
                    raise AnalysisValidationError(
                        f"Plot '{plot.name}' requests Branch Oracle statistics, but "
                        f"the matrix is unavailable for: {', '.join(unavailable)}. "
                        "Use only configurations with --crisp_branch_oracle_enable 1 "
                        "and --crisp_mode 2 or 4."
                    )

        loaded_rows = self._read_stat_rows(required_stats)
        frames = {}
        figures = {}
        for plot in plots:
            if isinstance(plot, Bar):
                frame, figure = self._compute_bar(plot, loaded_rows)
            else:
                frame, figure = self._compute_breakdown(plot, loaded_rows)
            frames[plot.name] = frame
            figures[plot.name] = figure

        files = self._publish(frames, figures) if self.save else {}
        combined = pd.concat(list(frames.values()), ignore_index=True)
        return AnalysisResult(data=combined, plots=figures, files=files, warnings=list(self._warnings))


__all__ = [
    "Analysis",
    "AnalysisError",
    "AnalysisResult",
    "AnalysisValidationError",
    "Bar",
    "Breakdown",
    "Metric",
    "MetricComputationError",
    "Target",
]
