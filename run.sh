#!/usr/bin/env bash
# Runs the whole project (`make reproduce`): tests, probes, matrix, oracle,
# checker, ZivSnap and the signed-error gate; optionally opens the live UI. Mirrors .github/workflows/verify.yml locally.
#
# Usage:
#   ./run.sh                # auto-detect a contracting GCC, run everything
#                           # ...then opens the live UI (native window; browser if no uv)
#   ./run.sh --no-ui        # checks only
#   ./run.sh --graph        # checks, then the UI in a browser
#   GCC=/path/to/gcc ./run.sh
#   ARCH=-march=x86-64-v3 ./run.sh   # enable FMA on baseline x86-64
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

bold() { printf '\033[1m%s\033[0m\n' "$1"; }
fail() { printf '\033[31mFAIL: %s\033[0m\n' "$1" >&2; exit 1; }

# --- 0. install anything missing (Windows: run.bat does this via tools/win/setup.ps1) ---
case "$(uname -s)" in *_NT*) ;; *) bash tools/deps.sh ;; esac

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

# --- 3. everything: unit tests, day-0 probes, compiler matrix, exact oracle,
#         checker, ZivSnap, signed-error gate (`make reproduce`) ---
bold "== make reproduce (the whole project) =="
make reproduce ${ARCH:+ARCH=$ARCH}
echo
bold "All checks passed."

# --- 4. then open the live UI, in this same shell ---
case "${1:-}" in
  --no-ui) exit 0 ;;
  --graph) exec make graph ;;
esac
if command -v uv >/dev/null 2>&1; then
  exec make app
fi
echo "uv not found: serving the UI in your browser instead (install uv for the native window)"
exec make graph
