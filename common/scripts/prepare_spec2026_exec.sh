#!/bin/bash
set -euo pipefail
jobs="$1"
phase="${2:-all}"
root=/tmp_home/application/cpu2026
ulimit -s unlimited
if [ "$phase" != build ] && [ ! -f "$root/version.txt" ]; then
  cd /setup_source
  bash ./install.sh -f -d "$root"
fi
[ "$(cat "$root/version.txt")" = "1.0.1" ]
if [ "$phase" = install ]; then
  printf 'SPEC2026 installation ready\n'
  exit 0
fi
cd "$root"
cp /scarab_infra/common/scripts/configs/spec2026-exec.cfg config/scarab-exec.cfg
set +u
source shrc
set -u
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=build --tune=base --copies=1 intrate fprate
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=runsetup --size=ref --tune=base --copies=1 intrate fprate
runcpu --config=scarab-exec --define build_ncpus="$jobs" --action=runsetup --size=test --tune=base --copies=1 intrate fprate
gcc --version > scarab-c-version.txt
g++ --version > scarab-cxx-version.txt
gfortran --version > scarab-fortran-version.txt
sha256sum config/scarab-exec.cfg > scarab-config.sha256
"$PIN_ROOT/pin" -version > scarab-pin-version.txt 2>&1
getconf GNU_LIBC_VERSION > scarab-libc-version.txt
python3 /scarab_infra/common/scripts/export_spec2026_workloads.py "$root"
printf 'SPEC2026 exec applications ready\n'
