"""History and result helpers for the sci CLI.

This module intentionally uses only the Python standard library so that
`./sci --history` and `./sci --result` can run without importing the heavier
simulation stack. Simulation execution is still handled by sci itself.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


JsonDict = Dict[str, Any]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_run_id() -> str:
    return uuid.uuid4().hex


def file_sha256(path: Path) -> Optional[str]:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def load_descriptor(path: Path) -> JsonDict:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Descriptor is not a JSON object: {path}")
    return data


def descriptor_path(repo_root: Path, descriptor_name: str) -> Path:
    name = descriptor_name[:-5] if descriptor_name.endswith(".json") else descriptor_name
    maybe_path = Path(descriptor_name)
    if maybe_path.suffix == ".json" or maybe_path.parent != Path("."):
        return maybe_path if maybe_path.is_absolute() else repo_root / maybe_path
    return repo_root / "json" / f"{name}.json"


def descriptor_name_from_path(repo_root: Path, path: Path) -> str:
    try:
        rel = path.resolve().relative_to((repo_root / "json").resolve())
        if rel.suffix == ".json":
            return str(rel.with_suffix(""))
    except ValueError:
        pass
    return path.stem


def experiment_dir(descriptor: JsonDict) -> Path:
    root_dir = descriptor.get("root_dir")
    experiment = descriptor.get("experiment")
    if not root_dir or not experiment:
        raise ValueError("Descriptor must include root_dir and experiment")
    return Path(str(root_dir)) / "simulations" / str(experiment)


def history_dir(root_dir: Path) -> Path:
    return Path(root_dir) / "simulations" / ".sci_history"


def global_runs_path(root_dir: Path) -> Path:
    return history_dir(root_dir) / "runs.jsonl"


def global_reports_path(root_dir: Path) -> Path:
    return history_dir(root_dir) / "reports.jsonl"


def local_runs_path(descriptor: JsonDict) -> Path:
    return experiment_dir(descriptor) / "sci_runs.jsonl"


def reports_dir(descriptor: JsonDict) -> Path:
    return experiment_dir(descriptor) / "reports"


def append_jsonl(path: Path, record: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True, ensure_ascii=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def append_run_event(record: JsonDict, descriptor: JsonDict) -> None:
    root_dir = Path(str(descriptor.get("root_dir", Path.home())))
    append_jsonl(global_runs_path(root_dir), record)
    try:
        append_jsonl(local_runs_path(descriptor), record)
    except ValueError:
        pass


def append_report_event(record: JsonDict, descriptor: JsonDict) -> None:
    root_dir = Path(str(descriptor.get("root_dir", Path.home())))
    append_jsonl(global_reports_path(root_dir), record)


def _git_output(path: Path, args: Sequence[str]) -> Optional[str]:
    if not path:
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(path), *args],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def git_snapshot(path: Optional[Path]) -> JsonDict:
    if path is None:
        return {"path": None, "hash": None, "dirty": None}
    path = Path(path)
    commit = _git_output(path, ["rev-parse", "--short", "HEAD"])
    status = _git_output(path, ["status", "--porcelain"])
    return {
        "path": str(path),
        "hash": commit,
        "dirty": None if status is None else bool(status),
    }


def config_names(descriptor: JsonDict) -> List[str]:
    configs = descriptor.get("configurations")
    if not isinstance(configs, dict):
        return []
    return [str(name) for name in configs.keys()]


def selected_config_names(descriptor: JsonDict) -> List[str]:
    names = config_names(descriptor)
    collect_stats = descriptor.get("collect_stats")
    selected = None
    if isinstance(collect_stats, dict):
        raw = collect_stats.get("configs")
        if isinstance(raw, list):
            selected = [str(item) for item in raw]
    if selected:
        known = set(names)
        return [name for name in selected if name in known]
    return names


def _configured_baseline(descriptor: JsonDict) -> Optional[str]:
    for section in ("visualize", "perf_analyze"):
        payload = descriptor.get(section)
        if isinstance(payload, dict):
            baseline = payload.get("baseline")
            if baseline:
                return str(baseline)
    return None


def resolve_baseline_and_comparators(
    descriptor: JsonDict,
    baseline_override: Optional[str] = None,
) -> Tuple[str, List[str], List[str]]:
    available = selected_config_names(descriptor)
    if not available:
        raise ValueError("Descriptor has no comparable configurations")

    all_configs = config_names(descriptor)
    if baseline_override is not None:
        if baseline_override not in all_configs:
            raise ValueError(f"Unknown baseline config '{baseline_override}'")
        if baseline_override not in available:
            raise ValueError(
                f"Baseline config '{baseline_override}' is not included in collect_stats.configs"
            )
        comparators = [name for name in available if name != baseline_override]
        return baseline_override, comparators, available

    baseline_candidates = []
    configured = _configured_baseline(descriptor)
    if configured:
        baseline_candidates.append(configured)
    baseline_candidates.append("baseline")
    if all_configs:
        baseline_candidates.append(all_configs[0])

    baseline = None
    for candidate in baseline_candidates:
        if candidate in available:
            baseline = candidate
            break
    if baseline is None:
        configured_text = configured or "baseline"
        raise ValueError(
            f"Baseline config '{configured_text}' is not included in collect_stats.configs"
        )

    comparators = [name for name in available if name != baseline]
    return baseline, comparators, available


def build_run_start(
    *,
    repo_root: Path,
    descriptor_name: str,
    descriptor_path_value: Path,
    descriptor: JsonDict,
    argv: Sequence[str],
    run_id: Optional[str] = None,
) -> JsonDict:
    baseline = None
    comparators: List[str] = []
    try:
        baseline, comparators, _ = resolve_baseline_and_comparators(descriptor)
    except ValueError:
        pass
    return {
        "event": "run_start",
        "run_id": run_id or new_run_id(),
        "timestamp": utc_now(),
        "start_epoch": time.time(),
        "descriptor_name": descriptor_name,
        "descriptor_path": str(descriptor_path_value),
        "descriptor_hash": file_sha256(descriptor_path_value),
        "root_dir": descriptor.get("root_dir"),
        "experiment": descriptor.get("experiment"),
        "configs": config_names(descriptor),
        "selected_configs": selected_config_names(descriptor),
        "baseline": baseline,
        "comparators": comparators,
        "command": list(argv),
        "infra_git": git_snapshot(repo_root),
        "scarab_git": git_snapshot(Path(str(descriptor["scarab_path"])) if descriptor.get("scarab_path") else None),
    }


def build_run_finish(start_record: JsonDict, *, returncode: int, error: Optional[str] = None) -> JsonDict:
    now = time.time()
    start_epoch = start_record.get("start_epoch")
    duration = None
    if isinstance(start_epoch, (int, float)):
        duration = now - float(start_epoch)
    record = {
        "event": "run_finish",
        "run_id": start_record.get("run_id"),
        "timestamp": utc_now(),
        "finish_epoch": now,
        "duration_sec": duration,
        "returncode": returncode,
        "status": "ok" if returncode == 0 else "failed",
        "descriptor_name": start_record.get("descriptor_name"),
        "descriptor_path": start_record.get("descriptor_path"),
        "root_dir": start_record.get("root_dir"),
        "experiment": start_record.get("experiment"),
    }
    if error:
        record["error"] = error
    return record


def discover_history_roots(repo_root: Path) -> List[Path]:
    # An independent checkout should list its registered projects, not every
    # unrelated experiment that happens to share the server user's home.
    roots = set()
    env_root = os.environ.get("SCI_ROOT_DIR")
    if env_root:
        roots.add(Path(env_root))
    json_dir = repo_root / "json"
    if json_dir.is_dir():
        for path in json_dir.glob("*.json"):
            try:
                data = load_descriptor(path)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            root_dir = data.get("root_dir")
            if root_dir:
                roots.add(Path(str(root_dir)))
    return sorted(roots, key=lambda item: str(item))


def _iter_jsonl(path: Path) -> Iterable[JsonDict]:
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    yield data
    except OSError:
        return


def load_runs(repo_root: Path, root_dirs: Optional[Sequence[Path]] = None) -> List[JsonDict]:
    roots = list(root_dirs) if root_dirs is not None else discover_history_roots(repo_root)
    starts: Dict[str, JsonDict] = {}
    finishes: Dict[str, JsonDict] = {}
    for root in roots:
        for record in _iter_jsonl(global_runs_path(Path(root))):
            run_id = str(record.get("run_id") or "")
            if not run_id:
                continue
            if record.get("event") == "run_start":
                starts[run_id] = record
            elif record.get("event") == "run_finish":
                finishes[run_id] = record

    runs: List[JsonDict] = []
    for run_id, start in starts.items():
        merged = dict(start)
        finish = finishes.get(run_id)
        if finish:
            merged["finish"] = finish
            merged["returncode"] = finish.get("returncode")
            merged["duration_sec"] = finish.get("duration_sec")
            merged["status"] = finish.get("status", "finished")
        else:
            merged["returncode"] = None
            merged["duration_sec"] = None
            merged["status"] = "running_or_detached"
        runs.append(merged)

    def sort_key(item: JsonDict) -> float:
        epoch = item.get("start_epoch")
        if isinstance(epoch, (int, float)):
            return float(epoch)
        return 0.0

    return sorted(runs, key=sort_key, reverse=True)


def format_duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)):
        return "-"
    seconds = int(round(float(seconds)))
    if seconds < 60:
        return f"{seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def format_history(runs: Sequence[JsonDict], limit: int = 10) -> str:
    shown = list(runs[:limit])
    if not shown:
        return "No sci simulation history found."
    rows = [
        ["idx", "status", "started", "duration", "descriptor", "experiment", "configs"],
    ]
    for idx, run in enumerate(shown):
        configs = run.get("selected_configs") or run.get("configs") or []
        config_text = ",".join(str(item) for item in configs)
        if len(config_text) > 36:
            config_text = config_text[:33] + "..."
        rows.append([
            str(idx),
            str(run.get("status") or "?"),
            str(run.get("timestamp") or "?"),
            format_duration(run.get("duration_sec")),
            str(run.get("descriptor_name") or "?"),
            str(run.get("experiment") or "?"),
            config_text,
        ])
    widths = [max(len(row[col]) for row in rows) for col in range(len(rows[0]))]
    lines = []
    for row_idx, row in enumerate(rows):
        line = "  ".join(cell.ljust(widths[col]) for col, cell in enumerate(row))
        lines.append(line)
        if row_idx == 0:
            lines.append("  ".join("-" * width for width in widths))
    return "\n".join(lines)


def resolve_result_target(repo_root: Path, target: str) -> Tuple[str, Path, Optional[JsonDict]]:
    if target.isdigit():
        index = int(target)
        runs = load_runs(repo_root)
        if index >= len(runs):
            raise ValueError(f"History index {index} is out of range; {len(runs)} run(s) available")
        run = runs[index]
        descriptor_path_text = run.get("descriptor_path")
        if not descriptor_path_text:
            raise ValueError(f"History record {index} has no descriptor path")
        path = Path(str(descriptor_path_text))
        name = str(run.get("descriptor_name") or descriptor_name_from_path(repo_root, path))
        return name, path, run

    path = descriptor_path(repo_root, target)
    name = descriptor_name_from_path(repo_root, path)
    return name, path, None


def _strip_ansi(text: str) -> str:
    import re

    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _parse_status_counts(status_text: str) -> JsonDict:
    clean = _strip_ansi(status_text)
    if "PRINTING SUMMARY TABLE:" not in clean:
        return {}
    table = clean.split("PRINTING SUMMARY TABLE:", 1)[1]
    counts = {
        "completed": 0,
        "failed": 0,
        "failed_prep": 0,
        "running": 0,
        "pending": 0,
        "non_existant": 0,
        "total": 0,
    }
    for raw_line in table.splitlines():
        if "|" not in raw_line:
            continue
        if raw_line.lower().startswith("configuration"):
            continue
        parts = [part.strip() for part in raw_line.split("|")]
        if len(parts) < 7:
            continue
        try:
            counts["completed"] += int(parts[1])
            counts["failed"] += int(parts[2])
            counts["failed_prep"] += int(parts[3])
            counts["running"] += int(parts[4])
            counts["pending"] += int(parts[5])
            counts["non_existant"] += int(parts[6])
            if len(parts) > 7:
                counts["total"] += int(parts[7])
        except ValueError:
            continue
    return counts


def status_probe(status_text: str, returncode: int) -> JsonDict:
    lower = status_text.lower()
    summary_present = "printing summary table:" in lower
    counts = _parse_status_counts(status_text)
    warnings = []
    if returncode != 0:
        warnings.append(f"status command returned {returncode}")
    if not summary_present:
        warnings.append("status summary table was not found")
    if "the current experiment does not seem to have been run yet" in lower:
        warnings.append("experiment does not seem to have been run yet")
    if counts.get("failed", 0) > 0 or counts.get("failed_prep", 0) > 0:
        failed_total = counts.get("failed", 0) + counts.get("failed_prep", 0)
        warnings.append(f"status summary reports {failed_total} failed run(s)")
    active_total = counts.get("running", 0) + counts.get("pending", 0)
    if active_total > 0:
        warnings.append(f"status summary reports {active_total} active or pending run(s)")
    if counts.get("non_existant", 0) > 0:
        warnings.append(f"status summary reports {counts['non_existant']} non-existent run(s)")
    return {
        "summary_present": summary_present,
        "returncode": returncode,
        "warnings": warnings,
        "counts": counts,
    }
