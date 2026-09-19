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

echo
echo "Contraction requires -O2 or above AND an arch with an FMA unit."
echo "On baseline x86-64 it never happens, so -ffp-contract=off is a no-op there."
echo "Clang and arm64 rows come from CI (.github/workflows/verify.yml)."
