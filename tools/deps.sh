#!/usr/bin/env bash
# Installs any missing build dependencies (C compiler, make, MPFR, Python 3.11+) on Linux/macOS.
# Called by run.sh; safe to run alone. Uses sudo only when a package manager needs it.
set -u

need=0
command -v make >/dev/null 2>&1 || need=1
command -v python3 >/dev/null 2>&1 || need=1
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' 2>/dev/null || need=1
echo 'int main(void){return 0;}' | cc -x c - -lmpfr -lgmp -o /dev/null 2>/dev/null || {
  # Homebrew keeps MPFR off the default search path; try it before concluding it is missing.
  b=$(brew --prefix 2>/dev/null) && echo 'int main(void){return 0;}' |
    cc -x c - -I"$b/include" -L"$b/lib" -lmpfr -lgmp -o /dev/null 2>/dev/null || need=1
}
[ "$need" = 0 ] && exit 0

echo "Installing missing dependencies..."
SUDO=""; [ "$(id -u)" != 0 ] && command -v sudo >/dev/null 2>&1 && SUDO=sudo
if command -v brew >/dev/null 2>&1; then
  brew install gcc make mpfr gmp python
elif command -v apt-get >/dev/null 2>&1; then
  $SUDO apt-get update && $SUDO apt-get install -y build-essential make libmpfr-dev libgmp-dev python3
elif command -v dnf >/dev/null 2>&1; then
  $SUDO dnf install -y gcc make mpfr-devel gmp-devel python3
elif command -v pacman >/dev/null 2>&1; then
  $SUDO pacman -S --needed --noconfirm base-devel mpfr gmp python
else
  echo "No supported package manager found. Install: a C compiler, make, MPFR, GMP, Python 3.11+." >&2
fi

# Python 3.11+ is required (the oldest the whole test suite is verified on). If the system one is older, get one
# through uv.
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' 2>/dev/null; then
  if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh && export PATH="$HOME/.local/bin:$PATH"
  fi
  echo "System python3 is older than 3.11; use: PY='uv run --python 3.13 python' ./run.sh" >&2
fi
