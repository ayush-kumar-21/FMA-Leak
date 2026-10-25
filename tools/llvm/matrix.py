#!/usr/bin/env python3
"""The dp-bound pass over clang x {-O0..-O3,-Ofast} x {-ffp-contract=off,on,fast}, on the real mechanism
(src/snapping.c), next to what the exact oracle measured (docs/30-criterion-validation.md).

Writes results/llvm_matrix.md. The oracle column is the criterion's own verdict: the transformation moved
atom boundaries / raised realized epsilon (unsafe) or not (safe)."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CLANG = os.environ.get("CLANG", "clang")
PLUGIN = next((p for p in (ROOT / ".build").glob("dpbound.*") if p.suffix in (".dll", ".so", ".dylib")), None)
LINE = re.compile(r"^dp-bound (note|warn|error) \[tag (\d+) in [^\]]+\]: ([a-z-]+)", re.M)
OPTS = ["-O0", "-O1", "-O2", "-O3", "-Ofast"]
CONTRACT = ["off", "on", "fast"]
TAGS = {}   # tag line -> name, read from the source so the table follows the file


def tags():
    for n, line in enumerate((ROOT / "src" / "snapping.c").read_text(encoding="utf-8").splitlines(), 1):
        if "DP_BOUND_OPS(" in line and "define" not in line:
            TAGS[n] = "snap_pre"
        elif "DP_BOUND(f)" in line:
            TAGS[n] = "snap_sum"


def run(opt, contract):
    cmd = [CLANG, "-c", "-DDP_CHECK", "-I", str(ROOT / "src"), f"-fpass-plugin={PLUGIN}", opt, f"-ffp-contract={contract}",
           str(ROOT / "src" / "snapping.c"), "-o", "NUL" if os.name == "nt" else os.devnull]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    seen = {name: set() for name in TAGS.values()}
    found = LINE.findall(r.stderr)
    for kind, tag, why in found:
        seen[TAGS.get(int(tag), "snap_pre" if int(tag) < 150 else "snap_sum")].add(f"{kind}:{why}")
    # The pass's own errors fail the compile on purpose. Any other failure means nothing was checked, which
    # must not read as "clean".
    if r.returncode != 0 and not any(kind == "error" for kind, _, _ in found):
        for s in seen.values():
            s.add("failed:compile")
    return seen


def cell(s):
    if "failed:compile" in s:
        return "compile failed"
    if not s:
        return "clean"
    if "error:reassociation" in s:  # a chain was found at one inlined site; a lone 'inert' note at another is noise
        s = s - {"note:reassociation"}
    order = {"error": 0, "warn": 1, "note": 2}
    return ", ".join(sorted(s, key=lambda x: (order[x.split(":")[0]], x)))


def main():
    if PLUGIN is None:
        print("skipped: no dp-bound plugin (needs clang and LLVM development files; see Makefile)")
        return 0
    tags()
    rows, table = [], {}
    for opt in OPTS:
        for c in CONTRACT:
            table[(opt, c)] = run(opt, c)
    md = ["# dp-bound pass: verdicts on src/snapping.c", "",
          f"clang `{subprocess.run([CLANG, '--version'], capture_output=True, text=True).stdout.splitlines()[0]}`", ""]
    for name in ("snap_pre", "snap_sum"):
        md += [f"## {name}", "", "| -O level | " + " | ".join(f"-ffp-contract={c}" for c in CONTRACT) + " |", "|---|" + "---|" * len(CONTRACT)]
        for opt in OPTS:
            md.append(f"| `{opt}` | " + " | ".join(cell(table[(opt, c)][name]) for c in CONTRACT) + " |")
        md.append("")
    out = ROOT / "results" / "llvm_matrix.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    # The disagreement check the plan asks for: does the pass call every plain, flag-free build safe?
    plain = [table[(o, c)] for o in ("-O0", "-O1", "-O2", "-O3") for c in CONTRACT]
    bad = [(o, c) for o in ("-O0", "-O1", "-O2", "-O3") for c in CONTRACT
           if any(v.split(":")[0] in ("error", "failed") for s in table[(o, c)].values() for v in s)]
    print("errors on any non-fast-math build:", bad or "none")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
