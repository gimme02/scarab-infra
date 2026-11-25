#!/bin/bash
set -euo pipefail
root=/tmp_home/application/cpu2017
run="$root/benchspec/CPU/525.x264_r/run/run_base_refrate_exec-m64.0000"
cd "$run"
# SPEC generates the YUV input during runsetup. Independent pass-2 runs also
# need the pass-1 statistics, which the harness normally creates sequentially.
[ -s BuckBunny.yuv ]
key=$(sha256sum x264_r_base.exec-m64 | cut -d' ' -f1)
if [ ! -s x264_stats.log ] || [ "$(cat .sci-pass1-binary-sha 2>/dev/null || true)" != "$key" ]; then
  ./x264_r_base.exec-m64 --pass 1 --stats x264_stats.log --bitrate 1000 --frames 1000 \
    -o sci_pass1.264 BuckBunny.yuv 1280x720 > sci_pass1.out 2> sci_pass1.err
  [ -s x264_stats.log ]
  printf '%s\n' "$key" > .sci-pass1-binary-sha
fi
# Keep provenance with the installed tree; do not put licensed inputs in Git.
gcc --version > "$root/scarab-c-version.txt"
g++ --version > "$root/scarab-cxx-version.txt"
gfortran --version > "$root/scarab-fortran-version.txt"
sha256sum "$root/config/scarab-exec.cfg" > "$root/scarab-config.sha256"
