#!/bin/sh
# Per-phase completion from PLAN.md checkboxes.
awk '
  /^## Phase/ { n=$3; ph=substr($0,4) }
  /^- \[x\]/ { d[n]++; t[n]++; name[n]=ph }
  /^- \[ \]/ { t[n]++; name[n]=ph }
  END { for (p=0;p<=9;p++) if (t[p]) printf "  %2d/%-2d  %s\n", d[p]+0, t[p], name[p] }
' PLAN.md
printf "  ----- \n  %2d/%-2d  TOTAL\n" "$(grep -c '^- \[x\]' PLAN.md)" "$(grep -c '^- \[' PLAN.md)"
