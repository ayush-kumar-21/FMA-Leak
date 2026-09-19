#!/bin/sh
# Emitted FP operations for the privacy-critical expression, per (arch, -O level).
# The ledger's "what the binary does" column comes from here, not from reading
# the source. Usage: tools/matrix.sh [gcc] [outdir]
set -e
GCC="${1:-gcc}"
OUT="${2:-.build}"
mkdir -p "$OUT"

FUSED='vfmadd[a-z0-9]*|vfnmadd[a-z0-9]*|fmadd|fmsub'
OPS='vfmadd[a-z0-9]*|vmulsd|vaddsd|mulsd|addsd|fmul|fadd|fmadd'

printf "%-11s %-8s %-24s %s\n" ARCH OPT "snap_pre ops" "contracted?"
printf -- "----------- -------- ------------------------ -----------\n"

for arch in "" "-march=x86-64-v3"; do
    if [ -z "$arch" ]; then name=baseline; else name=x86-64-v3; fi
    for opt in -O0 -O1 -O2 -O3 -Ofast; do
        if ! $GCC $opt $arch -Isrc -S src/snapping.c -o "$OUT/mx.s" 2>/dev/null; then
            printf "%-11s %-8s %-24s %s\n" "$name" "$opt" "(compile failed)" "-"
            continue
        fi
        ops=$(sed -n '/^snap_pre:/,/ret/p' "$OUT/mx.s" | grep -oiE "$OPS" | tr '\n' ' ')
        if echo "$ops" | grep -qiE "$FUSED"; then yn=YES; else yn=no; fi
        printf "%-11s %-8s %-24s %s\n" "$name" "$opt" "$ops" "$yn"
    done
done

# The conclusion is compiler-dependent, so derive it from the data rather than
# asserting it: GCC contracts only from -O2, Clang contracts even at -O0.
lowest=""
for opt in -O0 -O1 -O2 -O3; do
    $GCC $opt -march=x86-64-v3 -Isrc -S src/snapping.c -o "$OUT/mx.s" 2>/dev/null || continue
    if sed -n '/^snap_pre:/,/ret/p' "$OUT/mx.s" | grep -qiE "$FUSED"; then
        lowest="$opt"; break
    fi
done

echo
if [ -n "$lowest" ]; then
    echo "On an FMA-capable target this compiler contracts from $lowest upward."
    if [ "$lowest" = "-O0" ]; then
        echo "NOTE: it contracts even at -O0, so a debug build is NOT a contraction-free"
        echo "build. That holds for Clang, whose -ffp-contract=on is applied in the"
        echo "frontend during IR generation rather than as a backend optimisation."
    else
        echo "Unoptimised builds emit the unfused form."
    fi
else
    echo "This compiler emitted no fused op at any level on an FMA-capable target."
fi
echo "On baseline x86-64 nothing contracts at all, so -ffp-contract=off is a no-op."
echo "arm64 and x87 rows are not covered here."
