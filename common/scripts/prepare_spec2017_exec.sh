#!/bin/bash
set -euo pipefail
jobs="$1"
app=/tmp_home/application
if [ ! -f "$app/cpu2017/version.txt" ]; then
  cd /setup_source
  bash ./install.sh -f -d "$app/cpu2017"
fi
[ "$(cat "$app/cpu2017/version.txt")" = "1.0.5" ]
cd "$app/cpu2017"
cp /scarab_infra/common/scripts/configs/spec2017-exec.cfg config/scarab-exec.cfg
set +u
source shrc
set -u
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=build --tune=base --copies=1 intrate fprate
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=runsetup --size=ref --tune=base --copies=1 intrate fprate
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=runsetup --size=test --tune=base --copies=1 intrate fprate
bash /scarab_infra/common/scripts/finalize_spec2017_exec.sh
printf 'SPEC2017 exec applications ready\n'
