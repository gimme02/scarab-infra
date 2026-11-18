# Research history and analysis port

This checkout starts from upstream `litz-lab/scarab-infra` commit
`bbf331f77bae3f626981b5fde4212e1457b2dc3d` and carries the research features
from the working tree at `/home/cmk/scarab-infra-renew` (base commit
`1ccb1eefa64b6552bd8d627b9e36b88ef90fdf58`). The source checkout had uncommitted
changes, so its base commit alone does not identify the imported implementation.

## Run history and IPC results

```sh
./sci --history       # newest 10 simulation invocations; index 0 is newest
./sci --history 20
./sci --result 0
./sci --result BTB_repl_smoke_v002 --baseline baseline
./sci --result 0 --all --ipc-type cumulative
./sci --result 0 --top 3
```

Agents use the corresponding SCI MCP tools `sci_history` and `sci_result`.
History is stored under each descriptor's
`<root_dir>/simulations/.sci_history/runs.jsonl` and experiment `sci_runs.jsonl`.
The new checkout discovers only roots registered in its `json/*.json` files,
plus an explicit `SCI_ROOT_DIR`. It does not automatically include unrelated
history from the server user's home. No old simulation results or history were
copied into this checkout.

History status describes the **CLI invocation**. A successful Slurm submission
is not proof that simulations have completed. Always use `sci_status` for jobs.
Result indices are newest-first and can change after another invocation; use
the versioned descriptor name when a stable reference is needed. Results use
the recorded descriptor path, warn if its content hash changed, and support
single-config absolute IPC or multi-config comparisons.

`compare_ipc.py` is the existing SCI result backend, ported with the command.
Agents should call SCI rather than independently parsing raw stat files.

## Analysis framework

The public API is `Analysis`, `Target`, `Metric`, `Bar`, and `Breakdown` from
`scarab_stats`. It supports weighted simpoint aggregation, normalized metrics,
subsuite geometric means, automatic DIST and formula-based breakdowns, common
simpoint coverage for incomplete runs, and PNG/CSV/manifest exports.

The collector now writes `collected_stats.schema.json` alongside the CSV.
The sidecar binds the CSV content, effective descriptor/workload plan, column
identities, weights, and raw-versus-derived stat groups. Analysis detects stale
CSV/sidecar pairs. Legacy CSVs remain readable with a provenance warning.

Start with SCI MCP `sci_collect_stats`, then use:

```sh
python -m scarab_stats.scarab_analysis_template
```

Or open `scarab_stats/scarab_analysis_template.ipynb` with Jupyter started from
this repository. Both templates default to the local smoke descriptor and IPC
plots. Other counter examples are opt-in and require matching Scarab counters.
Saved outputs and references to old CRISP experiment paths were removed from
the notebook. Existing upstream quick-start documentation and notebooks remain.

The original CRISP validation rules and optional runtime-stat support remain
available for compatible research forks; those counters are not required by
the default upstream Scarab template. Old experiment-specific notebooks and
their saved data were not ported.

## Compatibility and validation

Upstream image identity, SDE/PIN toolchain, HOST_INSTRUCTIONS collection,
full stat-order verification, trace-list/download MCP tools, and force-kill
confirmation behavior were retained. The MCP wrapper additionally supports
detached sim/build/trace execution and returns the PID and log path.

The MCP configuration retains upstream agent guardrails. Upstream SCI refreshes
the server user's Claude guardrail scripts and hook registration when commands
run; this default behavior is unchanged. Codex MCP connection configuration is
scoped to the local research project.

```sh
python -m unittest discover -s tests -p 'test_*.py' -v
python -m unittest discover -s tools/mcp -p 'test_*.py' -v
```

The tests cover history selection, failure recording, real IPC table generation,
descriptor changes, weighted/formula/breakdown analysis, stale-schema rejection,
collector integration, MCP forwarding, and preservation of upstream tool options.
