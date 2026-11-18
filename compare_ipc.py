#!/usr/bin/env python3
"""
Compare IPC values from core.stat.0.out files in directory trees.
Extracts periodic IPC from core.stat.0.out and compares them side by side.
Supports baseline vs multiple comparison directories.
"""

import os
import re
import sys
import math
import json
from itertools import combinations
from pathlib import Path
from collections import defaultdict


def geometric_mean(values):
    """
    Calculate geometric mean of a list of values.
    Geometric mean = (x1 * x2 * ... * xn)^(1/n)
    """
    if not values:
        return 0
    # Use log to avoid overflow: geomean = exp(mean(log(values)))
    log_values = [math.log(v) for v in values if v > 0]
    if not log_values:
        return 0
    return math.exp(sum(log_values) / len(log_values))


def extract_ipc_from_log(log_path, ipc_type="periodic"):
    """
    Extract IPC value from core.stat.0.out file.
    By default uses the periodic IPC line:
      Periodic:   Cycles: ...  Instructions: ...  IPC: X.XXXXX
    If ipc_type == "cumulative", uses the cumulative IPC line:
      Cumulative: Cycles: ...  Instructions: ...  IPC: X.XXXXX
    """
    try:
        with open(log_path, 'r') as f:
            content = f.read()
            if ipc_type == "cumulative":
                pattern = (
                    r'^Cumulative:\s+Cycles:\s+[\d.]+\s+Instructions:\s+[\d.]+\s+IPC:\s+([\d.]+)'
                )
            else:
                pattern = (
                    r'^Periodic:\s+Cycles:\s+[\d.]+\s+Instructions:\s+[\d.]+\s+IPC:\s+([\d.]+)'
                )
            match = re.search(pattern, content, flags=re.MULTILINE)
            if match:
                return float(match.group(1))
            return None
    except Exception as e:
        print(f"Error reading {log_path}: {e}", file=sys.stderr)
        return None


def find_sim_logs(root_dir):
    """
    Find all core.stat.0.out files in the directory tree.
    Returns a dictionary mapping relative path to absolute path.
    """
    root_path = Path(root_dir).resolve()
    sim_logs = {}

    for sim_log in root_path.rglob('core.stat.0.out'):
        # Get relative path from root
        rel_path = sim_log.relative_to(root_path)
        sim_logs[str(rel_path)] = str(sim_log)

    return sim_logs


def get_benchmark_and_simpoint(rel_path):
    p = Path(rel_path)
    if len(p.parts) >= 2:
        bench = str(p.parent.parent)
    else:
        bench = str(p.parent)
    simpoint = p.parent.name
    return bench, simpoint


def load_workload_weights(db_path):
    """
    Load simpoint weights from workloads_db.json.
    Returns mapping: "suite/subsuite/workload" -> {simpoint_id: weight}
    """
    try:
        with open(db_path, "r") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error reading workloads DB '{db_path}': {e}", file=sys.stderr)
        return {}

    weights = {}
    for suite, suite_data in data.items():
        if not isinstance(suite_data, dict):
            continue
        for subsuite, subsuite_data in suite_data.items():
            if not isinstance(subsuite_data, dict):
                continue
            for workload, workload_data in subsuite_data.items():
                if not isinstance(workload_data, dict):
                    continue
                simpoints = workload_data.get("simpoints")
                if not isinstance(simpoints, list):
                    continue
                bench_key = str(Path(suite) / subsuite / workload)
                bench_weights = {}
                for sp in simpoints:
                    if not isinstance(sp, dict):
                        continue
                    weight = sp.get("weight")
                    cluster_id = sp.get("cluster_id")
                    segment_id = sp.get("segment_id")
                    if weight is None:
                        continue
                    if cluster_id is not None:
                        bench_weights[str(cluster_id)] = weight
                    if segment_id is not None:
                        bench_weights[str(segment_id)] = weight
                if bench_weights:
                    weights[bench_key] = bench_weights
    return weights


def aggregate_by_benchmark(results, weights_by_bench):
    bench_groups = defaultdict(list)
    for r in results:
        bench, simpoint = get_benchmark_and_simpoint(r["path"])
        r_with_ids = dict(r)
        r_with_ids["bench"] = bench
        r_with_ids["simpoint"] = simpoint
        bench_groups[bench].append(r_with_ids)

    aggregated = []
    for bench, group in bench_groups.items():
        bench_weights = weights_by_bench.get(bench)
        missing_weights = False

        def weighted_ipc(key):
            nonlocal missing_weights
            if not bench_weights:
                values = [r[key] for r in group if r[key] is not None]
                return sum(values) / len(values) if values else None
            items = []
            for r in group:
                ipc = r[key]
                if ipc is None:
                    continue
                weight = bench_weights.get(r["simpoint"])
                if weight is None:
                    missing_weights = True
                    continue
                items.append((ipc, weight))
            if not items:
                return None
            weight_sum = sum(weight for _, weight in items)
            if weight_sum == 0:
                return None
            # Normalize weights for the selected simpoints.
            normalized = [(ipc, weight / weight_sum) for ipc, weight in items]
            return sum(ipc * weight for ipc, weight in normalized)

        ipc1 = weighted_ipc("ipc1")
        ipc2 = weighted_ipc("ipc2")

        if bench_weights and missing_weights:
            print(f"Warning: Missing weights for some simpoints in '{bench}'.", file=sys.stderr)

        speedup = None
        if ipc1 is not None and ipc2 is not None:
            if ipc1 != 0:
                speedup = (ipc2 / ipc1 - 1) * 100
            else:
                speedup = 0 if ipc2 == 0 else float("inf")

        aggregated.append({
            "path": bench,
            "ipc1": ipc1,
            "ipc2": ipc2,
            "speedup": speedup,
        })

    return sorted(aggregated, key=lambda x: x["path"])


def aggregate_absolute_by_benchmark(results, weights_by_bench):
    bench_groups = defaultdict(list)
    for r in results:
        bench, simpoint = get_benchmark_and_simpoint(r["path"])
        r_with_ids = dict(r)
        r_with_ids["bench"] = bench
        r_with_ids["simpoint"] = simpoint
        bench_groups[bench].append(r_with_ids)

    aggregated = []
    for bench, group in bench_groups.items():
        bench_weights = weights_by_bench.get(bench)
        missing_weights = False

        if not bench_weights:
            values = [r["ipc"] for r in group if r["ipc"] is not None]
            ipc = sum(values) / len(values) if values else None
        else:
            items = []
            for r in group:
                ipc_value = r["ipc"]
                if ipc_value is None:
                    continue
                weight = bench_weights.get(r["simpoint"])
                if weight is None:
                    missing_weights = True
                    continue
                items.append((ipc_value, weight))
            if items:
                weight_sum = sum(weight for _, weight in items)
                ipc = None if weight_sum == 0 else sum(value * (weight / weight_sum) for value, weight in items)
            else:
                ipc = None

        if bench_weights and missing_weights:
            print(f"Warning: Missing weights for some simpoints in '{bench}'.", file=sys.stderr)

        aggregated.append({"path": bench, "ipc": ipc})

    return sorted(aggregated, key=lambda x: x["path"])


def print_absolute_ipc(root_dir, weights_by_bench=None, aggregate=True, ipc_type="periodic"):
    print("Absolute IPC:")
    print(f"  Dir: {root_dir}")
    print(f"  IPC type: {ipc_type}")
    if not aggregate:
        print("  Mode: All simpoints")
    print()

    logs = find_sim_logs(root_dir)
    if not logs:
        print("No core.stat.0.out files found in directory.")
        return

    results = []
    for rel_path in sorted(logs.keys()):
        results.append({
            "path": rel_path,
            "ipc": extract_ipc_from_log(logs[rel_path], ipc_type=ipc_type),
        })

    if aggregate:
        if weights_by_bench is None:
            weights_by_bench = {}
        results = aggregate_absolute_by_benchmark(results, weights_by_bench)

    print(f"{'Path':<60} {'IPC':>12}")
    print("=" * 75)
    for result in results:
        ipc = result["ipc"]
        ipc_str = f"{ipc:.4f}" if ipc is not None else "N/A"
        print(f"{result['path']:<60} {ipc_str:>12}")

    valid_results = [r for r in results if r["ipc"] is not None]
    missing_results = len(results) - len(valid_results)

    print()
    print("=" * 75)
    print("Summary:")
    if valid_results:
        values = [r["ipc"] for r in valid_results]
        avg_ipc = sum(values) / len(values)
        geomean_ipc = geometric_mean(values)
        print("  Arithmetic Mean:")
        print(f"    IPC: {avg_ipc:.4f}")
        print()
        print("  Geometric Mean:")
        print(f"    IPC: {geomean_ipc:.4f}")
        print()
        print(f"  Total results:  {len(valid_results)}")
    if missing_results:
        print(f"  Missing IPC:     {missing_results}")

    print()
    print("=" * 75)
    print("Subdirectory Summaries:")
    print()

    subdir_groups = defaultdict(list)
    for result in valid_results:
        path_parts = Path(result["path"]).parts
        if len(path_parts) > 0:
            subdir = path_parts[0]
            if len(path_parts) > 1:
                subdir = str(Path(path_parts[0]) / path_parts[1])
            subdir_groups[subdir].append(result)

    for subdir in sorted(subdir_groups.keys()):
        values = [r["ipc"] for r in subdir_groups[subdir]]
        print(f"  {subdir}:")
        print("    Arithmetic Mean:")
        print(f"      IPC: {sum(values) / len(values):.4f}")
        print("    Geometric Mean:")
        print(f"      IPC: {geometric_mean(values):.4f}")
        print(f"    Total results:  {len(values)}")
        print()



def compare_directories(
    dir1,
    dir2,
    top_only=False,
    selected_paths=None,
    weights_by_bench=None,
    aggregate=True,
    ipc_type="periodic",
):
    """
    Compare IPC values from core.stat.0.out files in two directories.
    If top_only is True, for each benchmark (grouped by parent directory of simpoint),
    only the result with the highest speedup is included.
    """
    print(f"Comparing directories:")
    print(f"  Dir1: {dir1}")
    print(f"  Dir2: {dir2}")
    print(f"  IPC type: {ipc_type}")
    if top_only:
        print("  Mode: Top performing simpoints only")
    print()

    # Find all core.stat.0.out files in both directories
    logs1 = find_sim_logs(dir1)
    logs2 = find_sim_logs(dir2)

    # Get all unique relative paths
    if selected_paths is not None:
        all_paths = sorted(selected_paths)
    else:
        all_paths = sorted(set(logs1.keys()) | set(logs2.keys()))

    if not all_paths:
        print("No sim.log files found in either directory.")
        return

    # Collect results
    results = []
    for rel_path in all_paths:
        ipc1 = None
        ipc2 = None

        if rel_path in logs1:
            ipc1 = extract_ipc_from_log(logs1[rel_path], ipc_type=ipc_type)

        if rel_path in logs2:
            ipc2 = extract_ipc_from_log(logs2[rel_path], ipc_type=ipc_type)

        # Calculate speedup safely
        speedup = None
        if ipc1 is not None and ipc2 is not None:
            if ipc1 != 0:
                speedup = (ipc2 / ipc1 - 1) * 100
            else:
                speedup = 0 if ipc2 == 0 else float('inf')

        results.append({
            'path': rel_path,
            'ipc1': ipc1,
            'ipc2': ipc2,
            'speedup': speedup
        })

    # Filter for top results if requested
    if top_only:
        # Separate matched and unmatched results
        matched_results = []
        unmatched_results = []
        for r in results:
            if r['ipc1'] is not None and r['ipc2'] is not None:
                matched_results.append(r)
            else:
                unmatched_results.append(r)

        # Group matched results by benchmark
        bench_groups = defaultdict(list)
        for r in matched_results:
            # Benchmark path is parent of parent of sim.log (rel_path)
            # e.g. spec2017/rate_int/xz/23529/sim.log -> spec2017/rate_int/xz
            p = Path(r['path'])
            # Assuming standard structure: benchmark/simpoint/sim.log
            # If path has fewer parts, treat as unique
            if len(p.parts) >= 2:
                bench = str(p.parent.parent)
            else:
                bench = str(p.parent)
            bench_groups[bench].append(r)

        # Select top result for each benchmark
        top_results = []
        for bench, group in bench_groups.items():
            # Sort by speedup descending
            # speedup is guaranteed to be float (or inf) for matched results
            group.sort(key=lambda x: x['speedup'], reverse=True)
            top_results.append(group[0])

        # Reconstruct results with top matched and all unmatched
        results = top_results + unmatched_results
        results.sort(key=lambda x: x['path'])

    if aggregate:
        if weights_by_bench is None:
            weights_by_bench = {}
        results = aggregate_by_benchmark(results, weights_by_bench)

    # Print header
    print(f"{'Path':<60} {'Dir1 IPC':>12} {'Dir2 IPC':>12} {'Diff':>12} {'% Change':>12}")
    print("=" * 110)

    # Print results
    for result in results:
        path = result['path']
        ipc1 = result['ipc1']
        ipc2 = result['ipc2']
        speedup = result['speedup']

        ipc1_str = f"{ipc1:.4f}" if ipc1 is not None else "N/A"
        ipc2_str = f"{ipc2:.4f}" if ipc2 is not None else "N/A"

        if ipc1 is not None and ipc2 is not None:
            diff = ipc2 - ipc1
            diff_str = f"{diff:+.4f}"
            if speedup == float('inf'):
                pct_str = "+inf%"
            elif speedup == float('-inf'):
                pct_str = "-inf%"
            elif speedup is not None:
                pct_str = f"{speedup:+.2f}%"
            else:
                pct_str = "N/A"
        else:
            diff_str = "N/A"
            pct_str = "N/A"

        print(f"{path:<60} {ipc1_str:>12} {ipc2_str:>12} {diff_str:>12} {pct_str:>12}")

    # Print summary statistics
    print()
    print("=" * 110)
    print("Summary:")

    valid_results = [r for r in results if r['ipc1'] is not None and r['ipc2'] is not None]
    if valid_results:
        # Arithmetic mean
        avg_ipc1 = sum(r['ipc1'] for r in valid_results) / len(valid_results)
        avg_ipc2 = sum(r['ipc2'] for r in valid_results) / len(valid_results)

        # Filter out inf values for speedup calculation
        finite_speedups = [r['speedup'] for r in valid_results if r['speedup'] is not None and not math.isinf(r['speedup'])]
        if finite_speedups:
            avg_pct = sum(finite_speedups) / len(finite_speedups)
        else:
            avg_pct = 0

        # Geometric mean
        geomean_ipc1 = geometric_mean([r['ipc1'] for r in valid_results])
        geomean_ipc2 = geometric_mean([r['ipc2'] for r in valid_results])
        geomean_speedup = (geomean_ipc2 / geomean_ipc1 - 1) * 100 if geomean_ipc1 > 0 else 0

        print(f"  Arithmetic Mean:")
        print(f"    IPC (Dir1): {avg_ipc1:.4f}")
        print(f"    IPC (Dir2): {avg_ipc2:.4f}")
        print(f"    SpeedUp:    {avg_pct:+.4f} ({avg_pct:+.2f}%)")
        print()
        print(f"  Geometric Mean:")
        print(f"    IPC (Dir1): {geomean_ipc1:.4f}")
        print(f"    IPC (Dir2): {geomean_ipc2:.4f}")
        print(f"    SpeedUp:    {geomean_speedup:+.4f} ({geomean_speedup:+.2f}%)")
        print()
        print(f"  Total comparisons:  {len(valid_results)}")

    only_in_dir1 = len([r for r in results if r['ipc1'] is not None and r['ipc2'] is None])
    only_in_dir2 = len([r for r in results if r['ipc1'] is None and r['ipc2'] is not None])

    if only_in_dir1 > 0:
        print(f"  Only in Dir1:       {only_in_dir1}")
    if only_in_dir2 > 0:
        print(f"  Only in Dir2:       {only_in_dir2}")

    # Print subdirectory-level summaries
    print()
    print("=" * 110)
    print("Subdirectory Summaries:")
    print()

    # Group results by first-level subdirectory
    subdir_groups = defaultdict(list)
    for result in valid_results:
        path_parts = Path(result['path']).parts
        if len(path_parts) > 0:
            # Use first subdirectory as key
            subdir = path_parts[0]
            # If there are more parts, include second level for better grouping
            if len(path_parts) > 1:
                subdir = str(Path(path_parts[0]) / path_parts[1])
            subdir_groups[subdir].append(result)

    # Print summary for each subdirectory
    for subdir in sorted(subdir_groups.keys()):
        subdir_results = subdir_groups[subdir]
        if subdir_results:
            # Arithmetic mean
            avg_ipc1 = sum(r['ipc1'] for r in subdir_results) / len(subdir_results)
            avg_ipc2 = sum(r['ipc2'] for r in subdir_results) / len(subdir_results)

            # Filter out inf values for speedup calculation
            finite_speedups = [r['speedup'] for r in subdir_results if r['speedup'] is not None and not math.isinf(r['speedup'])]
            if finite_speedups:
                avg_speedup = sum(finite_speedups) / len(finite_speedups)
            else:
                avg_speedup = 0

            # Geometric mean
            geomean_ipc1 = geometric_mean([r['ipc1'] for r in subdir_results])
            geomean_ipc2 = geometric_mean([r['ipc2'] for r in subdir_results])
            geomean_speedup = (geomean_ipc2 / geomean_ipc1 - 1) * 100 if geomean_ipc1 > 0 else 0

            print(f"  {subdir}:")
            print(f"    Arithmetic Mean:")
            print(f"      IPC (Dir1): {avg_ipc1:.4f}")
            print(f"      IPC (Dir2): {avg_ipc2:.4f}")
            print(f"      SpeedUp:    {avg_speedup:+.4f} ({avg_speedup:+.2f}%)")
            print(f"    Geometric Mean:")
            print(f"      IPC (Dir1): {geomean_ipc1:.4f}")
            print(f"      IPC (Dir2): {geomean_ipc2:.4f}")
            print(f"      SpeedUp:    {geomean_speedup:+.4f} ({geomean_speedup:+.2f}%)")
            print(f"    Total comparisons:  {len(subdir_results)}")
            print()


def select_top_paths(
    dir1,
    dir2,
    top_k=1,
    include_unmatched=False,
    weights_by_bench=None,
    ipc_type="periodic",
):
    """
    Select top-performing simpoints that maximize weighted speedup after renormalization.
    For each benchmark, selects K simpoints that maximize:
    Speedup(S) = (weighted IPC2) / (weighted IPC1) - 1
    where weighted IPC = sum(w_i * ipc_i) / sum(w_i) for i in S

    Uses greedy algorithm to approximate optimal selection.
    """
    logs1 = find_sim_logs(dir1)
    logs2 = find_sim_logs(dir2)

    all_paths = sorted(set(logs1.keys()) | set(logs2.keys()))
    if not all_paths:
        return []

    results = []
    for rel_path in all_paths:
        ipc1 = None
        ipc2 = None

        if rel_path in logs1:
            ipc1 = extract_ipc_from_log(logs1[rel_path], ipc_type=ipc_type)

        if rel_path in logs2:
            ipc2 = extract_ipc_from_log(logs2[rel_path], ipc_type=ipc_type)

        speedup = None
        if ipc1 is not None and ipc2 is not None:
            if ipc1 != 0:
                speedup = (ipc2 / ipc1 - 1) * 100
            else:
                speedup = 0 if ipc2 == 0 else float('inf')

        results.append({
            'path': rel_path,
            'ipc1': ipc1,
            'ipc2': ipc2,
            'speedup': speedup
        })

    matched_results = []
    unmatched_results = []
    for r in results:
        if r['ipc1'] is not None and r['ipc2'] is not None:
            matched_results.append(r)
        else:
            unmatched_results.append(r)

    bench_groups = defaultdict(list)
    for r in matched_results:
        p = Path(r['path'])
        if len(p.parts) >= 2:
            bench = str(p.parent.parent)
        else:
            bench = str(p.parent)
        bench_groups[bench].append(r)

    def select_weighted_top_k(group, bench, k):
        """
        Select K simpoints that maximize weighted speedup after renormalization.
        Maximizes: Speedup(S) = (weighted IPC2) / (weighted IPC1) - 1
        where weighted IPC = sum(w_i * ipc_i) / sum(w_i) for i in S.

        Exhaustive search over all combinations of size k to find the optimal set.
        """
        if weights_by_bench is None or bench not in weights_by_bench:
            # Fallback to speedup-based selection if no weights available
            group.sort(key=lambda x: x['speedup'], reverse=True)
            return group[:k]

        bench_weights = weights_by_bench[bench]

        # Prepare candidates with weights
        candidates = []
        for r in group:
            p = Path(r['path'])
            simpoint_id = p.parent.name
            weight = bench_weights.get(simpoint_id)
            if weight is None:
                weight = bench_weights.get(str(simpoint_id))
            if weight is None:
                continue
            if r['ipc1'] is None or r['ipc2'] is None:
                continue
            candidates.append({
                'path': r['path'],
                'ipc1': r['ipc1'],
                'ipc2': r['ipc2'],
                'weight': weight,
                'speedup': r['speedup']
            })

        if not candidates:
            group.sort(key=lambda x: x['speedup'], reverse=True)
            return group[:k]

        n = len(candidates)
        k_actual = min(k, n)
        if k_actual == 0:
            return []

        # Limit exhaustive search: if C(n,k) too large, fall back to greedy
        max_combos = 500_000
        try:
            from math import comb as nCk
        except ImportError:
            nCk = lambda n, k: math.factorial(n) // (math.factorial(k) * math.factorial(n - k))
        num_combos = nCk(n, k_actual) if k_actual <= n else 0
        if num_combos > max_combos:
            # Fallback to greedy when combination count is too high
            selected = _greedy_select_weighted_top_k(candidates, group, k_actual)
            return selected

        # Exhaustive search: find the combination that maximizes Speedup(S)
        best_speedup = float('-inf')
        best_combo = None
        for combo in combinations(range(n), k_actual):
            sum_w = sum(candidates[i]['weight'] for i in combo)
            sum_w_ipc1 = sum(candidates[i]['weight'] * candidates[i]['ipc1'] for i in combo)
            sum_w_ipc2 = sum(candidates[i]['weight'] * candidates[i]['ipc2'] for i in combo)
            if sum_w <= 0:
                continue
            weighted_ipc1 = sum_w_ipc1 / sum_w
            weighted_ipc2 = sum_w_ipc2 / sum_w
            if weighted_ipc1 <= 0:
                continue
            # Speedup(S) = weighted_ipc2 / weighted_ipc1 - 1 (maximize)
            speedup = (weighted_ipc2 / weighted_ipc1 - 1) * 100
            if speedup > best_speedup:
                best_speedup = speedup
                best_combo = combo

        if best_combo is None:
            group.sort(key=lambda x: x['speedup'], reverse=True)
            return group[:k_actual]
        selected_paths = {candidates[i]['path'] for i in best_combo}
        return [r for r in group if r['path'] in selected_paths]

    def _greedy_select_weighted_top_k(candidates, group, k):
        """Fallback greedy selection when exhaustive search is too large."""
        selected = []
        remaining = candidates.copy()
        for _ in range(min(k, len(candidates))):
            if not remaining:
                break
            best_idx = 0
            best_speedup = float('-inf')
            sum_w = sum(s['weight'] for s in selected)
            sum_w_ipc1 = sum(s['weight'] * s['ipc1'] for s in selected)
            sum_w_ipc2 = sum(s['weight'] * s['ipc2'] for s in selected)
            for idx, c in enumerate(remaining):
                nw = sum_w + c['weight']
                nw1 = sum_w_ipc1 + c['weight'] * c['ipc1']
                nw2 = sum_w_ipc2 + c['weight'] * c['ipc2']
                if nw <= 0:
                    continue
                w1 = nw1 / nw
                w2 = nw2 / nw
                if w1 <= 0:
                    continue
                speedup = (w2 / w1 - 1) * 100
                if speedup > best_speedup:
                    best_speedup = speedup
                    best_idx = idx
            chosen = remaining.pop(best_idx)
            selected.append(chosen)
            sum_w += chosen['weight']
            sum_w_ipc1 += chosen['weight'] * chosen['ipc1']
            sum_w_ipc2 += chosen['weight'] * chosen['ipc2']
        selected_paths = {s['path'] for s in selected}
        return [r for r in group if r['path'] in selected_paths]

    top_results = []
    top_by_bench = {}
    for bench, group in bench_groups.items():
        k = max(1, min(top_k, len(group)))
        selected = select_weighted_top_k(group, bench, k)
        top_results.extend(selected)
        top_by_bench[bench] = [r['path'] for r in selected]

    if include_unmatched:
        selected = [r['path'] for r in top_results + unmatched_results]
    else:
        selected = [r['path'] for r in top_results]

    unmatched_benches = set()
    if unmatched_results:
        for r in unmatched_results:
            p = Path(r["path"])
            if len(p.parts) >= 2:
                bench = str(p.parent.parent)
            else:
                bench = str(p.parent)
            unmatched_benches.add(bench)

    return sorted(set(selected)), top_by_bench, sorted(unmatched_benches)


def collect_configuration_results(
    config_dirs,
    selected_paths=None,
    weights_by_bench=None,
    aggregate=True,
    ipc_type="periodic",
):
    """Collect IPC values into one row per path and one column per config."""
    logs_by_config = [find_sim_logs(directory) for directory in config_dirs]
    if selected_paths is not None:
        all_paths = sorted(selected_paths)
    else:
        all_paths = sorted(set().union(*(set(logs) for logs in logs_by_config)))

    rows = []
    for rel_path in all_paths:
        values = []
        for logs in logs_by_config:
            log_path = logs.get(rel_path)
            values.append(
                extract_ipc_from_log(log_path, ipc_type=ipc_type) if log_path else None
            )
        rows.append({"path": rel_path, "ipcs": values})

    if not aggregate:
        return rows

    weights_by_bench = weights_by_bench or {}
    bench_groups = defaultdict(list)
    for row in rows:
        bench, simpoint = get_benchmark_and_simpoint(row["path"])
        item = dict(row)
        item["simpoint"] = simpoint
        bench_groups[bench].append(item)

    aggregated = []
    for bench, group in bench_groups.items():
        bench_weights = weights_by_bench.get(bench)
        values = []
        for config_index in range(len(config_dirs)):
            if not bench_weights:
                available = [
                    row["ipcs"][config_index]
                    for row in group
                    if row["ipcs"][config_index] is not None
                ]
                values.append(sum(available) / len(available) if available else None)
                continue

            weighted = []
            missing_weight = False
            for row in group:
                ipc = row["ipcs"][config_index]
                if ipc is None:
                    continue
                weight = bench_weights.get(row["simpoint"])
                if weight is None:
                    missing_weight = True
                    continue
                weighted.append((ipc, weight))
            if missing_weight:
                print(
                    f"Warning: Missing weights for some simpoints in '{bench}' (C{config_index}).",
                    file=sys.stderr,
                )
            weight_sum = sum(weight for _, weight in weighted)
            if not weighted or weight_sum == 0:
                values.append(None)
            else:
                values.append(
                    sum(ipc * weight for ipc, weight in weighted) / weight_sum
                )
        aggregated.append({"path": bench, "ipcs": values})

    return sorted(aggregated, key=lambda row: row["path"])


def _comparison_cell(baseline, value, is_baseline=False):
    if value is None:
        return "N/A"
    if is_baseline:
        return f"{value:.4f}"
    if baseline is None:
        return f"{value:.4f} (N/A)"
    if baseline == 0:
        change = 0.0 if value == 0 else float("inf")
    else:
        change = (value / baseline - 1) * 100
    change_text = "+inf%" if change == float("inf") else f"{change:+.2f}%"
    return f"{value:.4f} ({change_text})"


def print_configuration_table(
    config_dirs,
    selected_paths=None,
    weights_by_bench=None,
    aggregate=True,
    ipc_type="periodic",
):
    """Print all configurations in one C0/C1/... comparison table."""
    names = [Path(directory).resolve().name for directory in config_dirs]
    print("Configurations:")
    for index, name in enumerate(names):
        role = " [baseline]" if index == 0 else ""
        print(f"  C{index}{role}: {name}")
    print(f"IPC type: {ipc_type}")
    print(f"Mode: {'weighted benchmark aggregate' if aggregate else 'all simpoints'}")
    print()

    rows = collect_configuration_results(
        config_dirs,
        selected_paths=selected_paths,
        weights_by_bench=weights_by_bench,
        aggregate=aggregate,
        ipc_type=ipc_type,
    )
    if not rows:
        print("No core.stat.0.out files found in any configuration directory.")
        return

    headers = ["Path"] + [f"C{index}" for index in range(len(config_dirs))]
    rendered = []
    for row in rows:
        baseline = row["ipcs"][0]
        rendered.append(
            [row["path"]]
            + [
                _comparison_cell(baseline, value, is_baseline=index == 0)
                for index, value in enumerate(row["ipcs"])
            ]
        )
    widths = [
        max(len(headers[index]), max(len(row[index]) for row in rendered))
        for index in range(len(headers))
    ]
    print(" | ".join(headers[index].ljust(widths[index]) for index in range(len(headers))))
    print("-+-".join("-" * width for width in widths))
    for row in rendered:
        print(" | ".join(value.ljust(widths[index]) for index, value in enumerate(row)))

    print()
    print("Summary vs C0:")
    print(f"{'Config':<8} {'Mean':>12} {'Geomean':>12} {'Matched':>10}")
    print("-" * 45)
    baseline_count = sum(row["ipcs"][0] is not None for row in rows)
    print(f"{'C0':<8} {'baseline':>12} {'baseline':>12} {baseline_count:>10}")
    for index in range(1, len(config_dirs)):
        matched = [
            row for row in rows
            if row["ipcs"][0] is not None and row["ipcs"][index] is not None
        ]
        finite_changes = [
            (row["ipcs"][index] / row["ipcs"][0] - 1) * 100
            for row in matched if row["ipcs"][0] != 0
        ]
        mean = sum(finite_changes) / len(finite_changes) if finite_changes else None
        base_geo = geometric_mean([row["ipcs"][0] for row in matched])
        comp_geo = geometric_mean([row["ipcs"][index] for row in matched])
        geo = (comp_geo / base_geo - 1) * 100 if base_geo > 0 else None
        mean_text = f"{mean:+.2f}%" if mean is not None else "N/A"
        geo_text = f"{geo:+.2f}%" if geo is not None else "N/A"
        print(f"{f'C{index}':<8} {mean_text:>12} {geo_text:>12} {len(matched):>10}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Compare IPC values from core.stat.0.out files in directory trees.")
    parser.add_argument("dirs", nargs="+", help="Directories: baseline primary [secondary ...]")
    parser.add_argument(
        "--top",
        nargs="?",
        const=1,
        type=int,
        help="Only include the top-k simpoints by speedup for each benchmark (default 1)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Show statistics for all simpoints (no benchmark aggregation)",
    )
    parser.add_argument(
        "--ipc-type",
        choices=["periodic", "cumulative"],
        default="periodic",
        help="Which IPC metric to use from core.stat.0.out (default: periodic)",
    )

    args = parser.parse_args()

    baseline_dir = args.dirs[0]
    compare_dirs = args.dirs[1:]

    workloads_db_path = Path(__file__).resolve().parent / "workloads" / "workloads_db.json"
    weights_by_bench = load_workload_weights(workloads_db_path)

    # Check if directories exist
    for directory in args.dirs:
        if not os.path.isdir(directory):
            print(f"Error: Directory '{directory}' does not exist.", file=sys.stderr)
            sys.exit(1)

    if not compare_dirs:
        if args.top is not None:
            print("Warning: --top is ignored in absolute IPC mode.")
            print()
        if args.all:
            print("All simpoints mode: skipping benchmark aggregation.")
            print()
        print_configuration_table(
            [baseline_dir],
            weights_by_bench=weights_by_bench,
            aggregate=not args.all,
            ipc_type=args.ipc_type,
        )
        return

    selected_paths = None
    top_by_bench = None
    if args.all:
        print("All simpoints mode: skipping benchmark aggregation.")
        print()
    elif args.top is not None:
        if args.top < 1:
            print("Error: --top must be >= 1.", file=sys.stderr)
            sys.exit(1)
        selected_paths, top_by_bench, unmatched_benches = select_top_paths(
            baseline_dir,
            compare_dirs[0],
            top_k=args.top,
            include_unmatched=False,
            weights_by_bench=weights_by_bench,
            ipc_type=args.ipc_type,
        )
        print(f"Top-{args.top} selection is based on primary comparison.")
        if unmatched_benches:
            print("Warning: Skipping benchmarks with only unmatched simpoints:")
            for bench in unmatched_benches:
                print(f"  {bench}")
        if top_by_bench:
            print("Top simpoints per benchmark:")
            for bench in sorted(top_by_bench.keys()):
                simpoints = []
                for bench_path in top_by_bench[bench]:
                    simpoints.append(Path(bench_path).parent.name)
                simpoints_str = ", ".join(simpoints)
                print(f"  {bench}: {simpoints_str}")
        print()

    print_configuration_table(
        [baseline_dir, *compare_dirs],
            selected_paths=selected_paths,
            weights_by_bench=weights_by_bench,
            aggregate=not args.all,
            ipc_type=args.ipc_type,
        )


if __name__ == "__main__":
    main()
