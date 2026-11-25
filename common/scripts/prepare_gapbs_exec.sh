#!/bin/bash
set -euo pipefail
jobs="$1"
app=/tmp_home/application/gapbs
sha=87ec82aab39ab45c3c4e515fd3ddd6ed469b8e91
mkdir -p "$app/src" "$app/bin"
if [ ! -d "$app/src/gapbs/.git" ]; then
  git clone https://github.com/litz-lab/gapbs.git "$app/src/gapbs"
fi
cd "$app/src/gapbs"
[ -z "$(git status --porcelain)" ]
git checkout --detach "$sha"
make SERIAL=1 -j"$jobs"
make SERIAL=1 test
for name in bfs bc cc pr sssp tc converter; do
  install -m755 "$name" "$app/bin/$name"
done
git rev-parse HEAD > "$app/source-commit.txt"
g++ --version > "$app/compiler-version.txt"
gcc --version > "$app/c-version.txt"
gfortran --version > "$app/fortran-version.txt"
"$PIN_ROOT/pin" -version > "$app/pin-version.txt" 2>&1
getconf GNU_LIBC_VERSION > "$app/libc-version.txt"
printf 'GAPBS serial exec applications ready\n'
