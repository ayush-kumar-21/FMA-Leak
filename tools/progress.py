#!/usr/bin/env python3
"""Windows counterpart to progress.sh (same PLAN.md checkboxes, same output).
Exists only because cmd.exe has no awk; keep both in sync by hand."""
import re, collections

t = collections.Counter()
d = collections.Counter()
heading = {}
n = None
for line in open("PLAN.md", encoding="utf-8"):
    if line.startswith("## Phase"):
        n = re.match(r"## Phase (\d)", line).group(1)
        heading[n] = line[3:].strip()
    elif line.startswith("- ["):
        t.update([n])
        if line.strip().startswith("- [x]"):
            d.update([n])

for p in sorted(t):
    print(f"  {d[p]:>2}/{t[p]:<2}  {heading[p]}")
print("  ----- ")
print(f"  {sum(d.values()):>2}/{sum(t.values()):<2}  TOTAL")
