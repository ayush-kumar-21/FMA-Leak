"""Questions generated mechanically from the docs' own tables, so I did not choose them.

Every markdown table row whose label is unique across the corpus and whose value cell holds a number becomes
"What is the value of '<label>'?", answered by that cell. Deterministic: rerun it and the file does not change.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import rag  # noqa: E402

CLEAN = re.compile(r"[*`]|\\\|")


def rows():
    out = []
    # the AI feature's own docs describe this evaluation, so asking about them would be circular
    files = [ROOT / "README.md"] + [f for f in sorted((ROOT / "docs").glob("*.md")) if f.name not in ("63-local-ai.md", "64-rag.md")]
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or re.match(r"^\|[\s:|-]+\|?$", line):
                continue
            cells = [CLEAN.sub("", c).strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and cells[1]:
                out.append((f.name, cells))
    return out


def main():
    allrows = rows()
    count = Counter(re.sub(r"\s+", " ", c[0]).lower() for _, c in allrows)
    qs, seen = [], set()
    for name, cells in allrows:
        label = re.sub(r"\s+", " ", cells[0])
        val = cells[1]
        lead = re.match(r"~?(\d[\d,]*(?:\.\d+)?%?)", val)          # the cell must START with its number
        if count[label.lower()] != 1 or label.lower() in seen or not lead:
            continue
        words = re.findall(r"[A-Za-z]{3,}", label)
        if len(words) < 2 or len(label) > 70 or re.search(r"[=±+<>]", label):   # real words, not a formula
            continue
        seen.add(label.lower())
        main_num = lead.group(1).replace(",", "")
        qs.append({"q": "What is the value of '%s'?" % label, "kind": "answer",
                   "expect": [re.escape(main_num)], "from": name})
    qs.sort(key=lambda q: (q["from"], q["q"]))
    (ROOT / "tests" / "rag_questions_tables.json").write_text(json.dumps(qs, indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(qs), "questions from", len({q["from"] for q in qs}), "files")


if __name__ == "__main__":
    main()
