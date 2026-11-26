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


## 2026-11-26: BBV profiler thread-storage lifetime repair

The SPEC2026 marian cluster-only runs crashed in event_thread_init at
libfpg.so PC 0x720089f7. Disassembly maps this to std::map tree erasure during
assignment to raw dr_thread_alloc storage. The storage had never undergone C++
construction. Construct per_thread_data with placement new and call its
destructor before dr_thread_free. Fingerprint counting and selection are unchanged.

The check_fpg_thread_storage CMake target runs the actual DynamoRIO callbacks
on deliberately poisoned (0xa5) thread storage. It is an ALL build target, so
SCI-managed image builds fail if this initialization regresses. The test option
is off during normal profiling.

The optional spec2017_fpgfix image rebuilds only fingerprint_src on the exact
locally available spec2017:ff98248c2dbc toolchain (image ID
sha256:cb0da7289bdc17bbb9ae27155bf73b6bc9b7a7f71649d0a3cc9d4ec37c7ecf59).
Use SCI image preparation through a versioned cluster-only descriptor. The
base image must already be present; no benchmark binaries are embedded.
The standard spec2017 Dockerfile remains the complete from-source build path.
The fixed derived image is spec2017_fpgfix:1cb5f2725a88 (image ID
sha256:8a5b05d746337e52955762a68eea50f703685cd9097712de1e1adb4ad468d1f7).

SPEC2026 omnetpp failures instead report instrumented block/trace overflow.
Their retry descriptors set dynamorio_args to
-max_bb_instrs 256 -max_trace_bbs 32; later command-line options override the
legacy 4095 default. The short OneFifo workload successfully profiled and
registered SimPoints with this setting. Existing successful profiles are kept.

Validation: both unittest discovery suites pass (54 + 6); the poisoned-storage
DynamoRIO regression passes in the SCI image build. BR_LD_overlap repair
smoke v002 completes profiling, clustering and DB registration. Its BBV segment
is 1M solely because the reduced OneFifo workload has 33M instructions; the
initial 100M smoke produces a single vector, for which SimPoint 3.2 emits no
selected region. Full reference retries retain segment=100M, warmup=50M,
maxK=20 and their original input commands. Detailed per-run repair provenance
lives in the BR_LD_overlap control project's reports/cluster-repair-20261126.

## 2026-11-26: per-simulation runtime pins and concurrency

Simulation descriptors may set max_concurrent_simulations to a positive integer.
The local runner caps this at the existing 90%-of-host-core default; omitted
descriptors preserve their prior behavior. This permits a 10-job memtrace sweep
alongside 8 already-running BBV profiles within the user's total cap of 18.

image_tags maps a workload image group to an explicitly tagged local runtime,
e.g. {"allbench_traces": "spec2017:ff98248c2dbc"}. Simulation launch configures
the mapping before image preparation; SCI child processes inherit it through
SCI_IMAGE_TAGS. No pin leaves content-derived images as the default. A missing
pinned image fails preparation instead of silently building a different image.
This supports policy-only reruns using the existing verified SDE runtime after
unrelated fingerprint_src edits changed the default image content hash.

Explicit image pins are also preserved by simulation cleanup for future reruns.
