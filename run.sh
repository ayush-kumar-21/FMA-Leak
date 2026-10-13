#!/usr/bin/env bash
# Reproduces the whole project: progress, day-0 probes (F1/F2/F3/F5), and the
# signed-error thesis gate. Mirrors .github/workflows/verify.yml locally.
#
# Usage:
#   ./run.sh                # auto-detect a contracting GCC
#   GCC=/path/to/gcc ./run.sh
#   ARCH=-march=x86-64-v3 ./run.sh   # enable FMA on baseline x86-64
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

bold() { printf '\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\033[31mFAIL: %s\033[0m\n' "$1" >&2; exit 1; }

# --- 1. pick a GCC that actually contracts (AppleClang masquerades as gcc) ---
if [ -z "${GCC:-}" ]; then
  for c in gcc-16 gcc-15 gcc-14 gcc /opt/homebrew/opt/gcc/bin/gcc-16 /usr/local/opt/gcc/bin/gcc-16; do
    command -v "$c" >/dev/null 2>&1 || continue
    if "$c" --version 2>/dev/null | grep -qi "Apple clang"; then continue; fi
    GCC="$c"; break
  done
  if [ -z "${GCC:-}" ]; then
    fail "no real GCC found (AppleClang doesn't contract by default). Install one: brew install gcc"
  fi
fi
export GCC
echo "using GCC: $GCC ($("$GCC" --version | head -1))"
echo

# --- 2. plan progress ---
bold "== PLAN.md progress =="
./tools/progress.sh
echo

# --- 3. day-0 probes: F1 (contraction), F2 (pre-snap divergence), F3
#         (proposal's own experiment, guarded against vacuity), F5
#         (contraction-sensitivity map) ---
bold "== experiments/00_probe (F1, F2, F3, F5) =="
make -C experiments/00_probe clean all
echo

# --- 4. the thesis gate: is FMA ever worse than unfused arithmetic? ---
# needs Python >= 3.13 for math.fma. Prefer uv: it fetches a matching
# interpreter on its own rather than failing on whatever python3 is on PATH.
bold "== signed-error check (the thesis gate) =="
if command -v uv >/dev/null 2>&1; then
  uv run --python '>=3.13' experiments/00_probe/signed_error.py
else
  PY=python3
  command -v python3.13 >/dev/null 2>&1 && PY=python3.13
  "$PY" experiments/00_probe/signed_error.py
fi
echo

bold "All checks passed."
