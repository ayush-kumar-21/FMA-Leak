"""Re-score saved evaluation answers with the current matching rules, without calling the model.

    python3 tests/rescore.py .build/rag-eval-d-direct.json tests/rag_questions_d.json

Used when the scoring (not the answers) was wrong, e.g. a pattern that rejected "2 out of 16" for "2 / 16"."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_rag as E  # noqa: E402


def rescore(result_path, question_path):
    res = json.loads(Path(result_path).read_text(encoding="utf-8"))
    exp = {q["q"]: q for q in json.loads(Path(question_path).read_text(encoding="utf-8"))}
    tallies = {}
    for r in res["rows"]:
        q = exp[r["q"]]
        for mode in ("plain", "grounded"):
            a = r[mode]["answer"]
            if mode == "plain" and not a:
                continue
            abst = bool(E.ABSTAINS.search(a))
            ok = (all(E.has(p, a) for p in q["expect"]) and not abst) if q["kind"] == "answer" else abst
            t = tallies.setdefault((mode, q["kind"]), [0, 0])
            t[0] += ok
            t[1] += 1
    return tallies


if __name__ == "__main__":
    for (mode, kind), (ok, n) in sorted(rescore(sys.argv[1], sys.argv[2]).items()):
        print("%-9s %-13s %d/%d" % (mode, kind, ok, n))
