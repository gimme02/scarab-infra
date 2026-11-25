#!/usr/bin/env python3
"""Minimal stdio MCP server exposing scarab-infra's ./sci as tools.

No third-party deps: speaks MCP JSON-RPC over stdin/stdout directly.
"""

import json
import os
import shlex
from datetime import datetime
import subprocess
import sys
from pathlib import Path

REPO = Path(os.environ.get("SCI_REPO") or Path(__file__).resolve().parents[2]).resolve()
SCI = REPO / "sci"
PROTOCOL = "2024-11-05"

# name -> (sci flag, help, needs descriptor, extra timeout)
TOOLS = [
    ("sci_prepare_workload", "--prepare-workload", "Prepare native benchmark applications in an SCI-managed Docker image; inspect with sci_status.", True, 14400),
    ("sci_trace",         "--trace",         "Collect traces defined in json/<descriptor>.json.",                                  True,  1800),
    ("sci_result",        "--result",        "Compare IPC for a descriptor or recorded history index.",                            False, 600),
    ("sci_history",       "--history",       "List recent sci simulation runs.",                                                   False, 300),
    ("sci_status",        "--status",        "Run/node status for a sweep. Call this right after a launch and on every check-in.", True,  600),
    ("sci_sim",           "--sim",           "Launch the simulations defined in json/<descriptor>.json. A configuration whose binary is named scarab_<githash> is checked out and built automatically when it is not already cached, so pin the hashes you want in the descriptor rather than building them yourself.", True,  1800),
    ("sci_build_scarab",  "--build-scarab",  "Build scarab from the current working tree for json/<descriptor>.json. Never invoke the compiler directly, and never loop this over commits: to run several commits, name each one scarab_<githash> in the descriptor and let sci_sim build them.", True,  3600),
    ("sci_collect_stats", "--collect-stats", "Collect stats into collected_stats.csv. Never parse stats.out by hand.",             True,  1800),
    ("sci_visualize",     "--visualize",     "Plot IPC/speedup from collected stats.",                                             True,  900),
    ("sci_perf_analyze",  "--perf-analyze",  "Analyze IPC drift from collected stats.",                                            True,  900),
    ("sci_kill",          "--kill",          "Kill active simulations for a descriptor.",                                          True,  600),
    ("sci_list",          "--list",          "List workload group names.",                                                         False, 300),
    ("sci_list_traces",   "--list-traces",   "List what can be downloaded, with file counts and sizes. Bare it lists the published suites; with 'selector' it lists one level below, so spec2017 gives subsuites and spec2017.rate_int_v2 gives workloads.", False, 300),
    ("sci_fetch_traces",  "--fetch-traces",  "Download traces into trace_home. 'selectors' is a comma-separated list of suite[.subsuite[.workload[.simpoint]]], naming anything in workloads_db.json, or 'all'. Traces are not downloaded by --init, so this is how a machine gets them.", False, 14400),
]

DESC_SCHEMA = {
    "type": "object",
    "properties": {
        "descriptor": {"type": "string", "description": "Descriptor name, i.e. json/<name>.json without the path or extension."},
        "tail": {"type": "integer", "description": "Return only the last N lines of output (default 200, 0 = all)."},
    },
    "required": ["descriptor"],
}
KILL_SCHEMA = {
    "type": "object",
    "properties": dict(DESC_SCHEMA["properties"], force={
        "type": "boolean", "description": "Kill without confirmation (`--force`). Without it, sci refuses: there is no terminal to answer."}),
    "required": ["descriptor"],
}
NOARG_SCHEMA = {"type": "object", "properties": {"tail": {"type": "integer"}}, "required": []}
SELECTOR_SCHEMA = {
    "type": "object",
    "properties": dict(NOARG_SCHEMA["properties"], selectors={
        "type": "string",
        "description": "Comma-separated selectors, e.g. 'spec2017', "
                       "'spec2017.rate_fp_v2.povray_r', "
                       "'spec2017.rate_int_v2.perlbench_r.109678', or 'all'."}),
    "required": ["selectors"],
}
LIST_SCHEMA = {
    "type": "object",
    "properties": dict(NOARG_SCHEMA["properties"], selector={
        "type": "string",
        "description": "Optional: list one level below this selector."}),
    "required": [],
}


LAUNCH_SCHEMA = {
    "type": "object",
    "properties": {
        "descriptor": {"type": "string", "description": "Descriptor name without json/ or .json."},
        "detach": {
            "type": "boolean",
            "description": "Launch in the background and log under logs/ (default true).",
        },
        "tail": {"type": "integer", "description": "For detach=false, return only the last N lines."},
    },
    "required": ["descriptor"],
}
RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "target": {
            "type": "string",
            "description": "Descriptor name or history index such as 0 for the latest run.",
        },
        "baseline": {"type": "string", "description": "Optional configuration to use as C0."},
        "all": {"type": "boolean", "description": "Show every simpoint instead of weighted workload aggregates."},
        "top": {"type": "integer", "minimum": 1, "description": "Show the top N simpoints per workload."},
        "ipc_type": {"type": "string", "enum": ["periodic", "cumulative"]},
        "tail": {"type": "integer", "description": "Return only the last N lines (default 200, 0 = all)."},
    },
    "required": ["target"],
}
HISTORY_SCHEMA = {
    "type": "object",
    "properties": {
        "limit": {"type": "integer", "minimum": 1, "description": "Maximum number of recent runs (default 10)."},
        "tail": {"type": "integer", "description": "Return only the last N lines (default 200, 0 = all)."},
    },
    "required": [],
}
SPECIAL_SCHEMAS = {
    "sci_result": RESULT_SCHEMA,
    "sci_history": HISTORY_SCHEMA,
}
DETACHED_TOOLS = {"sci_sim", "sci_build_scarab", "sci_trace", "sci_prepare_workload"}
for _launch_tool in DETACHED_TOOLS:
    SPECIAL_SCHEMAS[_launch_tool] = LAUNCH_SCHEMA





def tool_defs():
    out = []
    for name, flag, desc, needs_desc, _ in TOOLS:
        out.append({
            "name": name,
            "description": f"{desc} (runs `./sci {flag}`)",
            "inputSchema": KILL_SCHEMA if name == "sci_kill"
            else SELECTOR_SCHEMA if name == "sci_fetch_traces"
            else LIST_SCHEMA if name == "sci_list_traces"
            else SPECIAL_SCHEMAS.get(name, DESC_SCHEMA if needs_desc else NOARG_SCHEMA),
        })
    return out


def launch_detached(cmd):
    """Launch like the cmk zsh `sim` wrapper: new session plus timestamped log."""
    logs_dir = REPO / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = logs_dir / f"{stamp}.log"
    suffix = 1
    while log_path.exists():
        log_path = logs_dir / f"{stamp}-{suffix}.log"
        suffix += 1

    try:
        with log_path.open("ab", buffering=0) as log_handle:
            process = subprocess.Popen(
                cmd,
                cwd=str(REPO),
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    except OSError as exc:
        return True, f"failed to launch `{shlex.join(cmd)}`: {exc}"

    return False, f"started: {shlex.join(cmd)}\npid: {process.pid}\nlog: {log_path}"



def run_tool(name, args):
    entry = next((t for t in TOOLS if t[0] == name), None)
    if entry is None:
        return True, f"unknown tool: {name}"
    _, flag, _, needs_desc, timeout = entry

    cmd = [str(SCI), flag]
    if name == "sci_result":
        target = str((args or {}).get("target", "")).strip()
        if not target:
            return True, "missing required argument: target"
        if target.endswith(".json"):
            target = target[:-5]
        cmd.append(Path(target).name)
        if (args or {}).get("all"):
            cmd.append("--all")
        top = (args or {}).get("top")
        if top is not None:
            if not isinstance(top, int) or isinstance(top, bool) or top < 1:
                return True, "top must be an integer >= 1"
            cmd.extend(["--top", str(top)])
        ipc_type = (args or {}).get("ipc_type")
        if ipc_type is not None:
            if ipc_type not in ("periodic", "cumulative"):
                return True, "ipc_type must be periodic or cumulative"
            cmd.extend(["--ipc-type", ipc_type])
        baseline = (args or {}).get("baseline")
        if baseline:
            cmd.extend(["--baseline", str(baseline)])
    elif name == "sci_history":
        limit = (args or {}).get("limit")
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
                return True, "limit must be an integer >= 1"
            cmd.append(str(limit))
    elif needs_desc:
        d = (args or {}).get("descriptor")
        if not d:
            return True, "missing required argument: descriptor"
        d = str(d).strip()
        if d.endswith(".json"):
            d = d[:-5]
        d = Path(d).name
        if not (REPO / "json" / f"{d}.json").exists():
            avail = sorted(p.stem for p in (REPO / "json").glob("*.json"))
            return True, f"no descriptor json/{d}.json. available: {', '.join(avail[:40])}"
        cmd.append(d)
    if name == "sci_kill" and (args or {}).get("force"):
        cmd.append("--force")
    if name == "sci_fetch_traces":
        selectors = str((args or {}).get("selectors") or "").strip()
        if not selectors:
            return True, "missing required argument: selectors (try sci_list_traces first)"
        cmd.append(selectors)
    if name == "sci_list_traces":
        selector = str((args or {}).get("selector") or "").strip()
        if selector:
            cmd.append(selector)

    if name in DETACHED_TOOLS and (args or {}).get("detach", True):
        return launch_detached(cmd)

    try:
        p = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return True, f"`{shlex.join(cmd)}` timed out after {timeout}s"

    out = (p.stdout or "") + (("\n[stderr]\n" + p.stderr) if p.stderr.strip() else "")
    n = (args or {}).get("tail", 200)
    if isinstance(n, int) and n > 0:
        lines = out.splitlines()
        if len(lines) > n:
            out = f"[... {len(lines) - n} earlier lines omitted ...]\n" + "\n".join(lines[-n:])
    return p.returncode != 0, out or "(no output)"


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        method, rid = req.get("method"), req.get("id")
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "scarab-infra", "version": "1.0.0"},
            }})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": tool_defs()}})
        elif method == "tools/call":
            params = req.get("params") or {}
            is_err, text = run_tool(params.get("name"), params.get("arguments") or {})
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": text}], "isError": is_err}})
        elif method in ("notifications/initialized", "notifications/cancelled"):
            continue
        elif rid is not None:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}})


if __name__ == "__main__":
    main()
