#!/bin/bash
set -e

source /usr/local/bin/utilities.sh

FPFILE=$1
OUTDIR=$2
# if specified, maxk will use the user provided value;
# if not specified, maxk will be calculated as the square root of the number of segments
USERK=${3:-0}
cd "$OUTDIR"
mkdir -p simpoints

lines=$(wc -l < "$FPFILE")
if [ "$lines" -lt 1 ]; then
    echo "Empty fingerprint" >&2
    exit 1
fi
if [ "$USERK" == "0" ]; then
    # intended to round to nearest int
    # but in fact it is just rouding down
    maxK=$(echo "(sqrt($lines)+0.5)/1" | bc)
else
    maxK=$USERK
fi

requestedK=$maxK
if [ "$maxK" -gt "$lines" ]; then maxK=$lines; fi
echo "fingerprint size: $lines, requested maxk: $requestedK, effective maxk: $maxK"
# binary search with maxK
spCmd="$tmpdir/simpoint -maxK $maxK -dim 100 -fixedLength off -numInitSeeds 10 -loadFVFile $FPFILE -saveSimpoints $OUTDIR/simpoints/opt.p -saveSimpointWeights $OUTDIR/simpoints/opt.w -saveVectorWeights $OUTDIR/simpoints/vector.w -saveLabels $OUTDIR/simpoints/opt.l -coveragePct .99 &> $OUTDIR/simpoints/simp.opt.log"
# search every one with maxK
# spCmd="$tmpdir/simpoint -k 1:$maxK -fixedLength off -numInitSeeds 1000 -loadFVFile $FPFILE -saveSimpoints $OUTDIR/simpoints/opt.p -saveSimpointWeights $OUTDIR/simpoints/opt.w -saveVectorWeights $OUTDIR/simpoints/vector.w -saveLabels $OUTDIR/simpoints/opt.l -coveragePct .99 &> $OUTDIR/simpoints/simp.opt.log"
echo "cluster fingerprint..."
echo "command: ${spCmd}"

start=$(date +%s)
eval "$spCmd"
end=$(date +%s)
report_time "simpointing" "$start" "$end"
test -s "$OUTDIR/simpoints/opt.p.lpt0.99"
test -s "$OUTDIR/simpoints/opt.w.lpt0.99"
