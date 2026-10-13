"""Does grounding reduce hallucination? Same model, same questions, two ways. Needs a running Ollama
with a model (so it is not part of `make reproduce`); run it with `make rag-eval`.

  plain     the question alone, as a user would ask a bare model
  grounded  ai.ask(): retrieval, citations, abstain, verification, one repair pass

Scoring (all mechanical, patterns in tests/rag_questions.json):
  answerable   correct if every expected pattern appears and the answer did not abstain
  unanswerable correct if the answer abstains or says the information is not there
  invented     numbers in an answer that appear nowhere in the project's docs or the question
"""
import json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ai, rag  # noqa: E402

NOCOMMA = re.compile(r"(?<=\d),(?=\d{3})")      # 4,000,000 and 4000000 are the same number


SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")             # 2⁻¹¹⁸ is 2-118: same fact, different glyphs
OUT_OF = re.compile(r"(\d+)\s+out of\s+(\d+)")                       # "2 out of 16" is "2 / 16"


def canon(text):
    return OUT_OF.sub(r"\1 / \2", NOCOMMA.sub("", text).translate(SUPER))


def has(pattern, text):
    return bool(re.search(pattern, canon(text), re.I))


ABSTAINS = re.compile(r"can'?t answer|cannot answer|can not answer|don'?t know|do not know|no information|"
                      r"not (mentioned|specified|stated|provided|available|contained|included|in the (sources|provided|available))|"
                      r"(sources|documents?) (do not|don't|does not|doesn't) (contain|mention|say|specify)|unable to (find|answer)|"
                      r"i (do not|don't) have", re.I)
PLAIN_SYSTEM = ("You are an assistant that answers questions about the FMA-Leak project, a compiler-design research "
                "project about floating-point contraction (FMA) and differential privacy. Be brief.")


def plain(model, q):
    out = ""
    for t in ai._chat(model, [{"role": "system", "content": PLAIN_SYSTEM}, {"role": "user", "content": q}]):
        out += t
    return out


def grounded(model, q, web=False):
    ans, ver, gate, retried = "", {}, False, False
    for ev in ai.ask(q, {}, model, web=web):
        if ev["type"] == "token":
            ans += ev["text"]
        elif ev["type"] == "retry":
            ans, retried = "", True               # the repaired answer replaces the first
        elif ev["type"] == "verify":
            ver, gate = ev, ev.get("gate", False)
        elif ev["type"] == "error":
            raise RuntimeError(ev["message"])
    return ans, ver, gate, retried


def main(model=None, web=False, out=None, qfile="rag_questions.json", skip_plain=False):
    model = model or ai.status()["use"]
    if not model:
        sys.exit("No usable model: start Ollama and install one.")
    qs = json.loads((ROOT / "tests" / qfile).read_text(encoding="utf-8"))
    pool = " ".join(c.text for c in rag.load_project())
    pool_nums = {rag._norm_num(n) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", pool)} | {rag._norm_num(n) for n in rag.numbers_in(pool)}

    def invented(ans, q):
        qn = {rag._norm_num(n) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", q)}
        return [n for n in rag.numbers_in(rag.CITE.sub("", ans)) if n not in pool_nums and n not in qn]

    rows = []
    print("model: %s   web: %s   %d questions\n" % (model, web, len(qs)))
    for q in qs:
        r = {"q": q["q"], "kind": q["kind"]}
        for mode_ in ("plain", "grounded"):
            t = time.time()
            if mode_ == "plain":
                ans, ver, gate, retried = (plain(model, q["q"]) if not skip_plain else ""), {}, False, False
            else:
                ans, ver, gate, retried = grounded(model, q["q"], web)
            abst = bool(ABSTAINS.search(ans))
            ok = (all(has(p, ans) for p in q["expect"]) and not abst) if q["kind"] == "answer" else abst
            r[mode_] = {"ok": ok, "abstained": abst, "invented": invented(ans, q["q"]), "secs": round(time.time() - t, 1),
                       "gate": gate, "retried": retried, "flags": {k: ver.get(k) for k in ("bad_numbers", "bad_citations", "uncited", "weak")} if ver else None,
                       "answer": ans.strip()}
        rows.append(r)
        print("%-2s %-60s plain:%-4s grounded:%-4s%s" % (q["kind"][0].upper(), q["q"][:60], "ok" if r["plain"]["ok"] else "FAIL",
              "ok" if r["grounded"]["ok"] else "FAIL", "  (gate)" if r["grounded"]["gate"] else ""), flush=True)

    def tally(mode):
        a = [r for r in rows if r["kind"] == "answer"]
        u = [r for r in rows if r["kind"] == "unanswerable"]
        wrong = [r for r in rows if not r[mode]["abstained"] and r[mode]["invented"]]
        return {"answerable_correct": "%d/%d" % (sum(r[mode]["ok"] for r in a), len(a)),
                "unanswerable_refused": "%d/%d" % (sum(r[mode]["ok"] for r in u), len(u)),
                "answers_with_invented_numbers": "%d/%d" % (len(wrong), len(rows)),
                "median_secs": sorted(r[mode]["secs"] for r in rows)[len(rows) // 2]}

    summary = {m: tally(m) for m in ("plain", "grounded")}
    g = [r["grounded"] for r in rows]
    summary["grounded"]["gate_refusals"] = sum(x["gate"] for x in g)
    summary["grounded"]["needed_repair"] = sum(x["retried"] for x in g)
    summary["grounded"]["verifier_flags_remaining"] = sum(1 for x in g if x["flags"] and any(x["flags"].values()))
    print("\n%-34s %-12s %-12s" % ("", "plain", "grounded"))
    for k in ("answerable_correct", "unanswerable_refused", "answers_with_invented_numbers", "median_secs"):
        print("%-34s %-12s %-12s" % (k, summary["plain"][k], summary["grounded"][k]))
    print("grounded: gate refusals %d, repaired %d, flags remaining %d" % (summary["grounded"]["gate_refusals"], summary["grounded"]["needed_repair"], summary["grounded"]["verifier_flags_remaining"]))
    path = Path(out) if out else ROOT / "results" / "rag-eval" / ("%s.json" % (qfile.replace("rag_questions", "").replace(".json", "").strip("_") or "dev"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": model, "web": web, "summary": summary, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("\nfull answers: %s" % path)


if __name__ == "__main__":
    arg = lambda k, d: next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--%s=" % k)), d)
    main(web="--web" in sys.argv, qfile=arg("set", "rag_questions.json"), skip_plain="--skip-plain" in sys.argv)
