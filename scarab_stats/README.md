# How to use

## High-level analysis template

For new analyses, copy `scarab_stats/scarab_analysis_template.py`, or open
`scarab_stats/scarab_analysis_template.ipynb` for the same workflow organized
into explained notebook steps. The public API is available from one import:

```python
import scarab_stats as ss

analysis = ss.Analysis(
    descriptor="json/my_experiment.json",
    targets=[ss.Target("spec2017", "rate_int_v2")],
)

result = analysis.run(
    ss.Bar(
        name="ipc_by_workload",
        metric=ss.Metric(
            "IPC",
            formula='stat("Periodic_Instructions") / stat("Periodic_Cycles")',
            mode="normalized",
        ),
        by="workload",
    )
)
```

If omitted, `baseline` is the descriptor's first configuration, `configs`
contains all descriptor configurations, and `targets` contains all descriptor
workloads. Use `by="workload"` for per-workload output or `by="subsuite"` for
the geometric mean of each scalar metric. `Bar` supports scalar COUNT stats and
arithmetic formulas over raw stats. Bar y-axis limits are fitted to the displayed
minimum and maximum with margin. By default every plot is exported as PNG and
CSV, with a manifest in the analysis output directory. Set `save=False` for
notebook-only inline plots without creating output files.

### CRISP Statistics V2 cohorts

`CRISP_BRANCH_{TP,FP,FN,TN}` and `CRISP_LOAD_{TP,FP,FN,TN}` use the
freeze-time **filter** decision and sum to their respective
`CRISP_BRANCH_CANDIDATES` / `CRISP_LOAD_CANDIDATES` on-path retired parents.
When Branch Oracle is enabled in BS/BLS, the separate candidate-wide
`CRISP_BRANCH_{TP,FP,FN,TN}_ORACLE` matrix sums to
`CRISP_BRANCH_CANDIDATES_ORACLE` (equal to the branch filter parent in that
run). Its prediction is filter-selected AND frozen-shadow-positive. In runs
without Branch Oracle the Oracle matrix is unavailable; zero counts are not a
zero-percent accuracy measurement. `Analysis.run()` rejects Oracle-matrix
plots that include such a configuration (including a disabled normalized
baseline), so select Oracle-enabled BS/BLS configurations for those plots.

`CRISP_LOAD_PROBE_{TP,FP,FN,TN}` instead describes only filter-selected,
resolved load gates. Its parent is `CRISP_LOAD_PROBE_RESOLVED`, **not**
`CRISP_LOAD_CANDIDATES`; do not compare these precisions as matched cohorts.
The old conditional `CRISP_BRANCH_SHADOW_{TP,FP,FN,TN}` matrix is replaced
by the candidate-wide `_ORACLE` matrix. Shadow scalar diagnostics remain.

Scheduling has separate `CRISP_ISSUE_READY_ATTEMPTS`,
`CRISP_ISSUE_ROI_GRANTS`, and `CRISP_ISSUE_ROI_RESPONSES` funnels. Each READY
or grant outcome has its own `_ATTRIBUTION_EVENTS` parent and an exclusive
on-path TP/FP/FN/TN, off-path, unresolved, outside-domain, or mixed-provenance
breakdown. These are event counts, not sink counts. Different configurations
can have different numbers of dynamic scheduling events.

### Automatic and manual breakdowns

`Breakdown(stat=...)` is the automatic DIST form. It expands raw members from
the representative stat's positive group and `_count`/`_total_count` family.
It supports `absolute` and baseline-relative `normalized` modes. To select a
contiguous range without listing every member, use the representative `stat`
as the first bin and set `bin_count`:

```python
ss.Breakdown(
    name="l1_hit_miss",
    stat="L1_HIT_count",
    bin_count=2,
    mode="absolute",
)
```

This selects `L1_HIT_count` and the next raw member in the same DIST group and
suffix family. Omitting both `bin_count` and `members` keeps the original
behavior of selecting the entire family. Use `members=[...]` for a
non-contiguous or explicitly ordered selection; `members` and `bin_count`
cannot be combined.

`Breakdown(components=...)` is the manual form for semantic classes assembled
from any raw stats. Component labels are shown in mapping order. It supports
`absolute` and `percent` modes; manual baseline normalization is intentionally
not supported.

```python
main_cbr_components = {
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

result = analysis.run(
    ss.Breakdown(
        name="main_cbr_outcomes",
        components=main_cbr_components,
        denominator=" + ".join(
            f"({formula})" for formula in main_cbr_components.values()
        ),
        mode="percent",
        by="workload",
    )
)
```

For `percent`, omitting `denominator` uses the component sum and produces a
100% stack. An explicit denominator is evaluated on the same weighted,
common-simpoint population as every component. If its value differs from the
component sum, the values are not renormalized: the stack shows the actual
coverage and `result.warnings` contains a
`manual_breakdown_denominator_mismatch` record for that workload/config.

For `by="subsuite"`, manual percentages are the arithmetic mean of workload
percentage vectors, so non-100% coverage remains visible. Absolute breakdowns
retain the existing geometric-mean-total plus average-composition policy.
Stacked breakdown axes always start at zero and add 8% headroom above the
largest stack.

Run `./sci --collect-stats <descriptor>` before analysis. The collector now
writes `collected_stats.schema.json`, which binds the CSV to its descriptor,
workload plan, raw stat groups, and file hash. Older CSVs remain readable with
a provenance warning.

The collector also imports `crisp_runtime.stat.0.csv` when a simpoint emits it.
The file is optional so experiments produced by older Scarab builds remain
collectable. To rebuild the canonical CSV for an experiment that has already
finished, run:

```bash
python3 scarab_stats/reaggregate_stats.py json/<descriptor>.json
```

This rewrites `<root_dir>/simulations/<experiment>/collected_stats.csv` and its
schema sidecar atomically, includes postprocessed rows, and skips incomplete
simpoints using the same defaults as automatic post-simulation collection. Use
`--output <path>` for a non-canonical destination or `--include-incomplete` to
keep incomplete simpoints as NaN columns.

To use the python scarab stats api, you first need to run an experiment using a descriptor JSON (found in the dcworkloads repo).

In the current fast-path workflow, you **first generate an experiment CSV** from that descriptor, then you load/plot from the CSV.
The descriptor JSON already encodes the root simulation directory and traces directory, so you no longer need to pass those paths
manually in Python.

The stats api is best used in a jupyter notebook. Any notebook that can be ran on the same machine as the simulations works.
I use vscode with the jupyter extention and the Remote - SSH extention to get a notebook running on bohr3

## Quickstart

### Using the quick start guide with jupyter notebooks
Prerequisites:
1) Install the jupyter notebook server with `pip3 install notebook` OR use the provided conda environment
2) Have serve_jupyter.sh in the directory you want to create the server
3) Have scarab_stats_quick_start.ipynb in the directory you want to create the server
4) Have scarab_stats.py in the directory you want to plot the figures
**You need the quick start guide and serve_jupyter.sh in the same directory**

Running the guide:
Run `pip3 install notebook` if notebook is not installed. If your distribution is adopting PEP 668 (Making Python base environments as "externally managed"), use venv. Then you can run `source serve_jupyter.sh` on bohr3 to start the server. It will take around 4 seconds to get a port, start the server, and generate the kill script.

To use it, you will need to create a SSH tunnel between bohr and your machine to forward the http traffic to your local machine. Commands to create and destroy the tunnel are automatically generated by the script and printed to stdout for the user to copy and paste into their terminal.
**This is not required if using vscode's Remote - SSH extension**. It will automatically create and close ssh tunnels to forward the traffic. The above **is** required if you use ssh in your terminal to access bohr.

Closing the guide:
If you created a SSH tunnel on your machine, you should close it. Use `ps -a -o pid,cmd | grep ssh` to find the process ID on your machine of the command you used to create the tunnel: `ssh -NfL localhost:PORT:localhost:PORT USERNAME@bohr3.soe.ucsc.edu`. Then use `kill PID` on the process id.

Then on bohr, run the stop_jupyter.sh script generated when the server was started.

Files generated:
The script will create two new files in the local directory to facilitate the conenction. The first is the kill script to kill the child notebook process (./stop_jupyter.sh), and the other is the log for the jupyter server (jupyter_log.txt). This log is useful for debugging, and is required for the script to grab the session token for the server.

### Using the library
To use it, first import the library using
`import scarab_stats`

Then create a `stat_aggregator` to generate and/or load an experiment CSV
`aggregator = scarab_stats.stat_aggregator()`

First generate a CSV (fast NumPy path):
`aggregator.write_experiment_csv_numpy("allbench_home/exp2.json", "allbench_home/exp2.csv", postprocess=True, skip_incomplete=True, jobs=8)`

Then load the CSV:
`experiment = aggregator.load_experiment_csv("allbench_home/exp2.csv")`

Then you can use any of the `stat_aggregator` class's plotting functions, or retreive data directly from the experiment

## Documentation
### stat_aggregator
#### load_experiment_csv
Arguments: (path: str)

Loads an experiment from a csv file. Equivalent to `Experiment(path)`

- path: Path to the csv file of the experiment

#### write_experiment_csv_numpy
Arguments: (experiment_file: str, outfile: str, slurm: bool = False, postprocess: bool = False, skip_incomplete: bool = False, jobs: int = 8)

Generate the experiment CSV using the fast NumPy-based collector. This reads the experiment descriptor JSON, expands it into
simpoint tasks, parses stats, and writes the CSV. If `postprocess` is True, derived IPC and distribution statistics are appended
to the same outfile.

- experiment_file: the experiment descriptor JSON
- outfile: path to write the CSV
- postprocess: if True, append derived IPC + distribution stats
- skip_incomplete: if True, skip incomplete simpoints (warnings printed)
- jobs: number of worker processes

#### plot_workloads 
Arguments: (experiment: Experiment, stats: List[str], workloads: List[str], 
            configs: List[str], speedup_baseline: str = None, title: str = "Default Title", x_label: str = "", 
            y_label: str = "", logscale: bool = False, bar_width:float = 0.35, 
            bar_spacing:float = 0.05, workload_spacing:float = 0.3, average: bool = False, colors = None, plot_name = None)

Generates a plot of all requested statistics aggregating stats across all simpoints for each workload. Can plot multiple workloads at once

- Experiment: The experiment object to be used
- experiment_name: The string name of the experiment, from the json file
- stats: A list of the names of all the desired stats to be plotted
- workloads: A list of the names of all workloads from the experiment to be plotted
- configs: A list of all the configs from the experiment to be plotted (minus the baseline, if desired)
- THE FOLLOWING ARE OPTIONAL
- speedup_baseline: If calculating speedups over a baseline config is desired put the name of the baseline config here
- title: The title of the plot
- x_label: The label of the x axis of the plot
- y_label: The label of the y axis of the plot. Default is Count or Speedup depending on if baseline provided
- logscale: Set y axis to logorithmic scaling
- bar_width: The width of bars for statistics
- bar_spacing: The size of the space between stat bars
- workload_spacing: The additional spacing added to differentiate stats of different workloads
- average: Add an extra group of the averages of all the stats
- colors: A list of colors for each different stat. Chosen dynamically if not set
- plot_name: The name of the file to save the plot in. By default it will show the graph without saving

#### plot_simpoints
Arguments: (experiment: Experiment, stats: List[str], workload: str, 
            configs: List[str], simpoints: List[str] = None, speedup_baseline: str = None, 
            title: str = "Default Title", x_label: str = "", y_label: str = "", 
            logscale: bool = False, bar_width:float = 0.35, bar_spacing:float = 0.05, workload_spacing:float = 0.3, 
            average: bool = False, colors = None, plot_name = None):

Generates a plot of all requested statistics, does NOT aggregate stats across each workload. Can plot multiple workloads and configs at once

- Experiment: The experiment object to be used
- experiment_name: The string name of the experiment, from the json file
- stats: A list of the names of all the desired stats to be plotted
- workload: The name of the workload from the experiment to be plotted
- configs: A list of all the configs from the experiment to be plotted (minus the baseline, if desired)
- THE FOLLOWING ARE OPTIONAL
- simpoints: Select specific simpoints to plot, and ignore rest. Default option plots all
- speedup_baseline: If calculating speedups over a baseline config is desired put the name of the baseline config here
- title: The title of the plot
- x_label: The label of the x axis of the plot
- y_label: The label of the y axis of the plot. Default is Count or Speedup depending on if baseline provided
- logscale: Set y axis to logorithmic scaling
- bar_width: The width of bars for statistics
- bar_spacing: The size of the space between stat bars
- workload_spacing: The additional spacing added to differentiate stats of different workloads
- average: Add an extra group of the averages of all the stats
- colors: A list of colors for each different stat. Chosen dynamically if not set
- plot_name: The name of the file to save the plot in. By default it will show the graph without saving

#### plot_configs
Arguments: (experiment: Experiment, stats: List[str], workloads: List[str], 
            configs: List[str], speedup_baseline: str = None, 
            title: str = "Default Title", x_label: str = "", y_label: str = "", 
            logscale: bool = False, bar_width:float = 0.35, bar_spacing:float = 0.05, workload_spacing:float = 0.3, 
            average: bool = False, colors = None, plot_name = None)

Generates a plot of all requested configs aggregating across workloads (with even weighting). Can plot multiple configs at once

- Experiment: The experiment object to be used
- experiment_name: The string name of the experiment, from the json file
- stats: A list of the names of all the desired stats to be plotted
- workloads: A list of the names of all workloads from the experiment to be plotted
- configs: A list of all the configs from the experiment to be plotted (minus the baseline, if desired)
- THE FOLLOWING ARE OPTIONAL
- speedup_baseline: If calculating speedups over a baseline config is desired put the name of the baseline config here
- title: The title of the plot
- x_label: The label of the x axis of the plot
- y_label: The label of the y axis of the plot. Default is Count or Speedup depending on if baseline provided
- logscale: Set y axis to logorithmic scaling
- bar_width: The width of bars for statistics
- bar_spacing: The size of the space between stat bars
- workload_spacing: The additional spacing added to differentiate stats of different workloads
- average: Add an extra group of the averages of all the stats
- colors: A list of colors for each different stat. Chosen dynamically if not set
- plot_name: The name of the file to save the plot in. By default it will show the graph without saving

#### plot_stacked
Arguments: (experiment: Experiment, stats: List[str], workloads: List[str], 
            configs: List[str], title: str = "Default Title", 
            bar_width:float = 0.35, bar_spacing:float = 0.05, workload_spacing:float = 0.3, colors = None, plot_name = None)

Generates a plot where the requested statistics are stacked into one bar to see the ratios between them. An example would be plotting 'BTB_OFF_PATH_MISS_count' and 'BTB_OFF_PATH_HIT_count' to show the ratio of hits and misses of the BTB when off path. Can only do one set of stats per graph right now, but can plot across multiple workloads and configs.

- Experiment: The experiment object to be used
- experiment_name: The string name of the experiment, from the json file
- stats: A list of the names of all the desired stats to be plotted
- workloads: A list of the names of all workloads from the experiment to be plotted
- configs: A list of all the configs from the experiment to be plotted (minus the baseline, if desired)
- THE FOLLOWING ARE OPTIONAL
- title: The title of the plot
- bar_width: The width of bars for statistics
- bar_spacing: The size of the space between stat bars
- workload_spacing: The additional spacing added to differentiate stats of different workloads
- colors: A list of colors for each different stat. Chosen dynamically if not set
- plot_name: The name of the file to save the plot in. By default it will show the graph without saving

#### plot_speedups
Arguments:(experiment: Experiment, experiment_baseline: Experiment, speedup_metric: str, 
            title: str = None, x_label: str = "", y_label: str = "", 
            baseline_conf = None, bar_width:float = 0.35, 
            bar_spacing:float = 0.05, workload_spacing:float = 0.3, 
            colors = None, plot_name = None, relative_lbls = False)

Plots speedup of each workload (aggregating all simpoints) for every config, of experiment/experiment_baseline. All configs must be present in BOTH experiment files. You can specify a baseline config to use for calculating speedups of speedups, which can be thought of as calculating exeriment(all_confs/baseline_conf)/exeriment_baseline(all_confs/baseline_conf).

- experiment: Experiment containing stats from improved code, the experiment runs you want to find the speedup of
- experiment_baseline: Experiment containing the baseline to compare `experiment` to. Contains stats from the old/unimproved code
- speedup_metric: What stat should be used for evaluating the speedup of each workload. Must be present in both experiments
- THE FOLLOWING ARE OPTIONAL
- title: The title to be displayed at the top of the graph. The default option states what experiments are being used to calculate the speedups
- x_label: The label to be put on the x axis of the graph
- y_label: The label to be put on the y axis of the graph. The default states the stat used for calculating speedup
- baseline_conf: Use this option to specify a baseline config, ignored if not set
- bar_width: The width of bars for statistics
- bar_spacing: The size of the space between stat bars
- workload_spacing: The additional spacing added to differentiate stats of different workloads
- colors: A list of colors for each different stat. Chosen dynamically if not set
- plot_name: The name of the file to save the plot in. By default it will show the graph without saving
- relative_lbls: If true, speedups are represented as "+20.0%" or "-5.0%". If false, the same speedups would be labeled as "1.2" and "0.95" respectively. **Default True**

#### diff_stats_all
Arguments: (experiment_baseline: Experiment, experiment_new: Experiment, 
            diff_thresh: float = 50, must_contain: str = None)

**NOTE:** Partially implemented due to diff_stats being more useful. Creates a lot of data that is difficult to manage. Two csvs (dev_dbg.csv and avg_dbg.csv) are created containing the standard deviation and average data (respectively) for analysis if needed

Determines which stats are 'differing' and calculates their averages and standard deiations. Does not aggregate simpoints, and cannot do recursive diffs (for these features see `diff_stats`)

- experiment_baseline: Experiment containing the baseline to compare `experiment` to. Contains stats from the old/unimproved code
- experiment_new: Experiment containing stats from improved code, the experiment runs you want to find the speedup of
- diff_thresh: The threshold difference from the baseline required to consider a stat as differing
- must_contain: A string that must be found in stat names to select them for diff checking. **Ignored if None (default)**. This is useful because there are different types of stats. count or count_total stats differ by wildly varying amounts, so it is useful to only select the pct stats and check use a diff_thresh of 5 to get stats with a 5% difference.

#### diff_stats 
Arguments: (experiment_baseline: Experiment, experiment_new: Experiment, 
            workload: str, config: str, diff_thresh: float = 0.05, 
            must_contain: str = None, baseline_config: str = None,
            diff_type: str = "differential")

Calculates the differing stats between two experiments. Can take a difference of a differece if a baseline config is provided. Multiple diff types are allowed

Arguments:
- experiment_baseline: Old, unimproved experiment runs
- experiment_new: New experiment which need improvement measured
- workload: The workload to measure improvements on
- config: The configuration to measure improvements on
- diff_thresh: The threshold at which something is considered different
- must_contain: Stats not containing this substring are ignored. **All stats are considered if must_contain is None (default)**
- baseline_config: For multi-level diffs, use this to choose a config as a baseline. **Ignored if None (default)**. If set, the diff is as follows experiment_new(config/baseline_config)/experiment_baseline(config/baseline_config)
- diff_type: The type of diff to be used. **Default is "differential"**. Two types of diff are implemented, "difference" and "differential". "difference" is implemented using subtraction so the magnitude of stat differences ranges wildly, and it can be hard to tell which experiment performed better based on the sign when using a basline_config. "differential" is implemented using divison and inherently 'normalizes' the data, so all differences are decimal ratios. When the baseline stat is higher than the new stat, the stat will be represented as the negative of its reciprocal (-1/x if x<1 and x != 0 else x for x in stats). This meand if the *baseline* stat is 4 greater, then diff_stats will print it as a difference of -4 instead of 0.25. 

### Experiment
The experiment class is used to store all the data about an experiment, containing all stats

#### Constructor
Arguments: (path: str)

Using Experiment(path) will automatically load an experiment from a saved csv file

- path: path of saved file

#### retrieve_stats
Arguments: (experiment: str, config: List[str], stats: List[str], workload: List[str], 
            aggregation_level:str = "Workload", simpoints: List[str] = None)

Gets statistics as a dictionary format is different depending on agregation level. Each one can be accessed using the following keys:
aggregation_level = "Workload": f"{config} {workload} {statistic}"
aggregation_level = "Simpoint": f"{config} {workload} {simpoint} {statistic}"
aggregation_level = "Config": f"{config} {statistic}"

- experiment: The name of the experiment you want data from
- config: A list of the configurations you want data from
- workload: A list of workloads you want data from
- THE FOLLOWING ARE NOT REQUIRED
- aggregation_level: The level that stats should be agregated to. "Workload" "Simpoint" or "Config"
- simpoints: For aggregation level "Simpoint", optionally provide which simpoints you want data from. Default is all

#### Derived stats and saving
The current `Experiment` class is a read-only view over a generated CSV. To create derived stats, either:
- regenerate the CSV with `postprocess=True`, or
- compute derived values in your analysis code using `experiment.retrieve_stats(...)` / `experiment.return_raw_data(...)`.

#### get_experiments
Arguments: None

Returns a list of all the names of all the experiments contained in the experiment object
**ORDERING IS NON-DETERMINISTIC**. If you rely on the order of get_experiments for retreiving your data the experimentes selected may be different run-to-run.

#### get_configurations
Arguments: None

Returns a list of all the names of all the configurations contained in the experiment object
**ORDERING IS NON-DETERMINISTIC**. If you rely on the order of get_configurations for retreiving your data the configurations selected may be different run-to-run.

#### get_workloads
Arguments: None

Returns a list of all the names of all the workloads contained in the experiment object
**ORDERING IS NON-DETERMINISTIC**. If you rely on the order of get_workloads for retreiving your data the workloads selected may be different run-to-run.

#### get_stats
Arguments: None

Returns a list of all the names of all the stats contained in the experiment object
**ORDERING IS NON-DETERMINISTIC**. If you rely on the order of get_stats for retreiving your data the stats selected may be different run-to-run.
