#!/usr/bin/env python3
"""Compile-time cost of the dp-bound pass on src/snapping.c: the same -O2 compile with and without the plugin.
Writes results/llvm_overhead.txt."""
import os
import statistics
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CLANG = os.environ.get("CLANG", "clang")
PLUGIN = next((p for p in (ROOT / ".build").glob("dpbound.*") if p.suffix in (".dll", ".so", ".dylib")), None)
if PLUGIN is None:
    print("skipped: no dp-bound plugin (needs clang and LLVM development files; see Makefile)")
    raise SystemExit(0)
N = 25
NUL = "NUL" if os.name == "nt" else os.devnull
SRC = str(ROOT / "src" / "snapping.c")


def timed(cmd):
    t = time.perf_counter()
    subprocess.run(cmd, check=True, capture_output=True)
    return (time.perf_counter() - t) * 1000


def main():
    base = [CLANG, "-c", "-O2", "-I", str(ROOT / "src"), SRC, "-o", NUL]
    tagged = [CLANG, "-c", "-O2", "-DDP_CHECK", "-I", str(ROOT / "src"), f"-fpass-plugin={PLUGIN}", SRC, "-o", NUL]
    timed(base), timed(tagged)  # warm the disk cache
    a, b = [], []
    for _ in range(N):  # interleaved, so drift hits both equally
        a.append(timed(base))
        b.append(timed(tagged))
    ma, mb = statistics.median(a), statistics.median(b)
    text = (f"src/snapping.c at -O2, {N} interleaved runs each, median wall time of the whole clang process\n"
            f"  without the pass: {ma:7.1f} ms   (min {min(a):.1f}, max {max(a):.1f})\n"
            f"  with the pass:    {mb:7.1f} ms   (min {min(b):.1f}, max {max(b):.1f})\n"
            f"  overhead:         {mb - ma:+7.1f} ms  ({(mb / ma - 1) * 100:+.1f}%)\n"
            "  includes loading the plugin DLL and the three tags' two snapshots; runs on one machine, one file\n")
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "llvm_overhead.txt").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
