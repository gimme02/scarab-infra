#!/usr/bin/env python3
"""Rebuild collected_stats.csv for an already completed Scarab experiment.

The output defaults to the canonical location derived from the descriptor:
  <root_dir>/simulations/<experiment>/collected_stats.csv
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence


def _ensure_import_path() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    repo_root_text = str(repo_root)
    if repo_root_text not in sys.path:
        sys.path.insert(0, repo_root_text)


def _canonical_output(descriptor_path: Path) -> Path:
    try:
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Unable to read descriptor {descriptor_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid descriptor JSON {descriptor_path}: {exc}") from exc

    if descriptor.get("descriptor_type") != "simulation":
        raise ValueError("Reaggregation only supports simulation descriptors.")

    root_dir = descriptor.get("root_dir")
    experiment = descriptor.get("experiment")
    if not root_dir or not experiment:
        raise ValueError("Descriptor must define both 'root_dir' and 'experiment'.")

    return Path(root_dir).expanduser() / "simulations" / str(experiment) / "collected_stats.csv"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Rebuild collected_stats.csv from completed Scarab simpoint outputs."
    )
    parser.add_argument("descriptor", help="Path to the simulation descriptor JSON.")
    parser.add_argument(
        "-o",
        "--output",
        help="Output CSV path. Defaults to the experiment's canonical collected_stats.csv.",
    )
    parser.add_argument("--jobs", type=int, default=8, help="Worker processes to use (default: 8).")
    parser.add_argument(
        "--include-incomplete",
        action="store_true",
        help="Keep incomplete simpoints as NaN columns instead of skipping them.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    descriptor_path = Path(args.descriptor).expanduser().resolve()

    try:
        output_path = (
            Path(args.output).expanduser().resolve()
            if args.output
            else _canonical_output(descriptor_path)
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.jobs < 1:
        print("ERROR: --jobs must be at least 1.", file=sys.stderr)
        return 2

    _ensure_import_path()
    from scarab_stats import stat_aggregator

    written = stat_aggregator().write_experiment_csv_numpy(
        str(descriptor_path),
        str(output_path),
        postprocess=True,
        skip_incomplete=not args.include_incomplete,
        jobs=args.jobs,
    )
    print(f"Reaggregated CSV: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
