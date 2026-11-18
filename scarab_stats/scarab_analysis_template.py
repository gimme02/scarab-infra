"""Copy this file and edit only the analysis arguments below."""

import scarab_stats as ss


DESCRIPTOR = "json/BTB_repl_smoke_v002.json"

# None selects every workload already selected by DESCRIPTOR.
TARGETS = None

# None uses the first descriptor configuration as baseline and all descriptor
# configurations as plotted configs.
BASELINE = None
CONFIGS = None

analysis = ss.Analysis(
    descriptor=DESCRIPTOR,
    targets=TARGETS,
    baseline=BASELINE,
    configs=CONFIGS,
    incomplete="renormalize",
)

MAIN_CBR_COMPONENTS = {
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
MAIN_CBR_DENOMINATOR = " + ".join(
    f"({formula})" for formula in MAIN_CBR_COMPONENTS.values()
)

PLOTS = [
    ss.Bar(
        name="ipc_by_workload",
        metric=ss.Metric(
            name="IPC",
            formula=(
                'stat("Periodic_Instructions") / '
                'stat("Periodic_Cycles")'
            ),
            mode="normalized",
        ),
        by="workload",
        y_label="IPC normalized to baseline",
    ),
    ss.Bar(
        name="ipc_by_subsuite",
        metric=ss.Metric(
            name="IPC",
            formula=(
                'stat("Periodic_Instructions") / '
                'stat("Periodic_Cycles")'
            ),
            mode="normalized",
        ),
        by="subsuite",
        y_label="IPC normalized to baseline",
    ),

]

# Optional: enable after confirming these counters exist in your Scarab build.
# PLOTS.append(
#     ss.Breakdown(
#         name="main_cbr_outcomes",
#         components=MAIN_CBR_COMPONENTS,
#         denominator=MAIN_CBR_DENOMINATOR,
#         mode="percent",
#         by="workload",
#         y_label="Conditional branch outcomes (%)",
#     )
# )

# Automatic DIST breakdowns still use one representative stat. Members from
# the same positive group and _count/_total_count family are expanded.
# PLOTS.append(
#     ss.Breakdown(
#         name="map_stage_breakdown",
#         stat="MAP_STAGE_RECEIVED_OPS_0_count",
#         mode="absolute",
#         by="workload",
#     )
# )

# CRISP V2: these matrices have deliberately different denominators.
# The branch Oracle matrix exists only when Branch Oracle is enabled in BS/BLS;
# its four bins sum to CRISP_BRANCH_CANDIDATES_ORACLE. A disabled Oracle is
# unavailable, not a measured zero-accuracy predictor.
# PLOTS.append(ss.Breakdown(
#     name="branch_oracle_accuracy",
#     stat="CRISP_BRANCH_TP_ORACLE_count",
#     bin_count=4,
#     mode="absolute",
#     by="workload",
# ))
# The load-probe matrix is diagnostic for filter-selected resolved load gates;
# its four bins sum to CRISP_LOAD_PROBE_RESOLVED, not CRISP_LOAD_CANDIDATES.
# PLOTS.append(ss.Breakdown(
#     name="load_probe_diagnostic",
#     stat="CRISP_LOAD_PROBE_TP_count",
#     bin_count=4,
#     mode="absolute",
#     by="workload",
# ))

result = analysis.run(*PLOTS)

print(result.data)
print(result.files)
for warning in result.warnings:
    print("WARN:", warning["message"])
