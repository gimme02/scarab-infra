# Native execution workloads

Use `simulation_type: "exec"` to run a native application through Scarab's
PIN frontend. The exec runner calls `scarab_launch.py`, which selects
`--frontend pin_exec_driven`. This path requires an executable and its inputs;
memtrace archives cannot supply them.

## SCI-managed preparation

`./sci --prepare-workload NAME` (MCP `sci_prepare_workload`) reads
`json/NAME.json`. It uses the existing SCI `spec2017` image identity/build
workflow and runs a fixed preparation script as the invoking UID/GID. Source
media and the interface checkout are mounted read-only, and application output
is mounted writable. A lock in `application_dir` prevents overlapping setup.
`./sci --status NAME` / MCP `sci_status` reads the setup status JSON in
`root_dir/notes/NAME/status.json`. A detached PID is only launch confirmation.

SPEC example (use an existing, licensed CPU2017 1.0.5 ISO extracted into source_dir):

```json
{
  "descriptor_type": "workload_setup",
  "experiment": "PROJECT_exec_prepare_spec2017_v001",
  "root_dir": "/home/USER/research/PROJECT",
  "application_dir": "/home/USER/research/applications/exec_v001",
  "workload": "spec2017",
  "source_dir": "/home/USER/research/applications/exec_v001/media/cpu2017",
  "jobs": 6
}
```

The script uses the official installer, `runcpu --action=build`, and
`runcpu --action=runsetup` for ref/test inputs of intrate/fprate. The `exec-m64`
compiler configuration is in `common/scripts/configs/spec2017-exec.cfg`. A
separate SPEC setup descriptor with `"phase": "inputs"` (no source_dir needed)
prepares x264 pass-1 statistics for independent pass-2 execution and records
compiler/configuration provenance. Use this phase after a build if input
preparation needs to be repeated without recompilation.

For GAPBS use `"workload": "gapbs"` and omit source_dir. SCI checks out
litz-lab/gapbs commit `87ec82aab39ab45c3c4e515fd3ddd6ed469b8e91`, builds with
`SERIAL=1`, runs the upstream test suite, and installs the six kernel binaries
plus converter under `application_dir/gapbs/bin`. This is the fork already
used by the upstream GAPBS workload image. Both suites use the same compiler
and PIN runtime image.

## Simulation descriptors

Set application_dir to the prepared root. Select the additive workload DB
entries `spec2017/exec_rate_int` (20 inputs), `spec2017/exec_rate_fp` (16 inputs),
and `gapbs/exec_kron20` (6 kernels). A suite selector uses workload=null and
cluster_id=null, with top_simpoint=false. Each simulation entry has
`simulation_type: "exec"`. Use a commit-pinned Scarab binary and a supported
architecture, as with other SCI simulations.

SPEC commands invoke the benchmark ELF directly, with the argument sequence
from the official reference `speccmds.cmd`. The runner copies each run directory
privately, rewrites absolute paths, and `SCARAB_COPY_LOCAL_RUNDIR=1` provides
relative-path inputs in the simulator's working directory. GAPBS generates its
kron20 graph via `-g 20 -k 16`; the generation phase is part of program-start runs.

These entries deliberately have no inherited SimPoint offsets or weights.
Cluster 0 is a program-start sample, not a representative region. Generate new
BBVs/SimPoints from these binaries and inputs before weighted performance
experiments. Always run a short smoke, check sci_status, and collect through
sci_collect_stats before using scarab_stats.Analysis with the CSV schema.

References: upstream README and docs/README.add_workload.md;
https://www.spec.org/cpu2017/Docs/install-guide-unix.html ;
https://www.spec.org/cpu2017/Docs/runcpu.html ;
https://github.com/sbeamer/gapbs .

## SPEC CPU2026 candidate workloads

`workload_setup` also accepts `"workload": "spec2026"`. Use the official CPU2026
1.0.1 ISO, extracted to a dedicated source_dir, and the same application root;
it installs as `application_dir/cpu2026`, alongside cpu2017 and gapbs.

- `phase: "install"` runs the official installer and tool/source integrity checks.
- `phase: "build"` uses the installed tree, builds intrate/fprate, creates ref/test
  run directories, and exports `cpu2026/scarab-workloads.json` plus
  `scarab-command-manifest.json` from the official reference commands.
- Omit phase (or use `"all"`) to run both stages; source_dir is required for
  install/all. Build-only does not need the ISO mount.

The compiler config is derived from the ISO's Example-gcc-linux-x86.cfg with
C18/C++17/Fortran-2018, its GCC 9 compatibility branch, exec-m64 label, copies=1,
and `-O2 -march=x86-64 -fno-tree-vectorize -no-pie`. The shared spec2017 image
supplies GCC/G++/GFortran 9.4.0; its image name does not select the benchmark suite.
The setup script raises the stack limit as recommended by SPEC. Exported
workloads also set SCARAB_EXEC_UNLIMITED_STACK=1 so the exec runner inherits an
unlimited stack; exec_stack_limit.txt records the applied runtime value.

The exported definitions are additive `spec2026/exec_rate_int` and
`spec2026/exec_rate_fp` entries. Import them without replacing other suites.
They have no SimPoint offsets/weights and make no claim of representative
sampling. Program-start execution is only a setup smoke until separate BBV and
SimPoint work has been requested and completed.

Official setup: https://www.spec.org/cpu2026/Docs/install-guide-unix.html

## Standalone execution-driven SimPoints (`cluster_only`)

Use a trace descriptor with `workload_manager: "manual"`, all
`trace_configurations[].trace_type: "cluster_only"`, and
`max_concurrent_workloads` (default 4). Each configuration requires positive
`segment_size` (BBV interval) and `clustering_k` (maximum K), plus the usual
suite/subsuite/workload, image and executable fields. Optional `run_name`
is a unique directory/container key when suites have identical workload names.
`source_workload` records the original program-start DB identity. Prefer a new
subsuite for each sampling profile so old definitions and experiments remain valid.

For a 50M warmup / 100M detailed / maxK20 profile, set:

```json
{"trace_type":"cluster_only", "segment_size":100000000,
 "clustering_k":20, "warmup":50000000}
```

Warmup does not change BBV generation. In the subsequent simulation descriptor,
set each simulation's `warmup` to 50000000. The registered exec `segment_size`
sets the detailed interval to 100000000. Do not override `--inst_limit` or
`--full_warmup` in configuration params: the exec runner computes the limit and
clips warmup at program start. K is an upper bound; fewer clusters are normal.

The SCI trace action prepares images serially, runs bounded parallel BBV jobs,
and registers each successful input in `workloads_db.json` and the top-SimPoint
DB. No memtrace or pinball is generated; execution subsequently fast-forwards
from program start. Existing unrelated DB fields/modes are preserved. A new
profile cannot overwrite another profile's existing SimPoints. Invalid or
incomplete clustering output is not registered. The existing SCI convention is
preserved: DB `cluster_id` is the zero-based instruction-region index from the
first column of `opt.p`; `segment_id` is the cluster label from its second column.

`sci_status` reports pending/running/registered/failed counts from
`<root_dir>/simpoint_flow/<trace_name>/cluster_only_status.json`. Logs and the
BBV/clustering metadata are retained per input. Some inputs may be registered
while others remain incomplete. To prevent launching a partial suite, add
`requires_cluster_only: ["<absolute path to cluster_only_status.json>"]` to the
simulation descriptor. Verification requires every expected input to be
registered and its profile hash to match the DB. Use a new descriptor version
for retries; only unchanged profile registrations are idempotent.

`SCARAB_COPY_LOCAL_RUNDIR=1 SCARAB_PRIVATE_COPY=1` gives fingerprinting a private
writable copy of reference inputs and redirects absolute run-directory arguments.
`SCARAB_EXEC_UNLIMITED_STACK=1` opts SPEC CPU2026 into its required stack setting.
The BBV flow retains the existing longest-thread selection when a program creates
multiple threads and records the thread count/selection in the completion
metadata. Such workloads need review before treating the result as a complete
multithreaded performance estimate. Standalone exec clustering keeps the original
SimPoint choices; the 15M oversized *trace* substitution does not apply to 100M
exec regions. The parallel Slurm trace pipeline's existing mode-4 behavior is
unchanged; standalone DB registration currently supports the manual runner.

After an acknowledged SCI stop, standalone cluster-only status is marked
`stopped`; active inputs become `interrupted` and completed registrations remain
intact. Queued inputs remain pending. Interrupted fingerprint generation must
restart from program start. A new descriptor may contain only unfinished inputs;
its subsequent simulation should require both the new status manifest and a
validated `completed` manifest of the reused registrations, covering the original
input set without overlap. Changing concurrency in a descriptor does not resize
an already running executor.
