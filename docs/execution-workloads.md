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
