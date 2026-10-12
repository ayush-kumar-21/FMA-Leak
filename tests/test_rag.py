"""Retrieval, abstention, answer verification, the web allowlist, and the repair pass.
Deterministic: no Ollama and no network (the model and fetches are stubbed)."""
import json
import re
import sys
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ai  # noqa: E402
import rag  # noqa: E402

QS = json.loads((ROOT / "tests" / "rag_questions.json").read_text(encoding="utf-8"))


class Tokens(unittest.TestCase):
    def test_identifiers_contribute_their_parts(self):
        t = rag.tokens("ln_cr and snap_pre")
        self.assertIn("ln_cr", t)
        self.assertIn("ln", t)
        self.assertIn("pre", t)

    def test_plurals_and_stopwords(self):
        self.assertEqual(rag.tokens("the draws"), ["draw"])


class Chunking(unittest.TestCase):
    def test_markdown_chunks_carry_their_heading_path(self):
        cs = rag.chunk_markdown("d.md", "# Top\n\nintro text here that is long enough\n\n## Cost\n\nthe cost table text is long enough")
        self.assertTrue(any(c.where == "d.md › Top › Cost" for c in cs))

    def test_code_fences_do_not_start_headings(self):
        cs = rag.chunk_markdown("d.md", "# A\n\n```\n# not a heading\n```\n\nsome body text long enough here")
        self.assertEqual({c.where for c in cs}, {"d.md › A"})


class Retrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.idx = rag.Index(rag.load_project())

    def test_every_answerable_question_finds_its_facts_in_the_top_six(self):
        """The guard against a retrieval regression. Patterns were checked to exist in the corpus."""
        missing = []
        for q in QS:
            if q["kind"] != "answer":
                continue
            txt = re.sub(r"(?<=\d),(?=\d{3})", "", " ".join(h[2].text for h in self.idx.search(q["q"], 6)))
            if not all(re.search(p, txt, re.I) for p in q["expect"]):
                missing.append(q["q"])
        self.assertEqual(missing, [])

    def test_the_gate_never_refuses_an_answerable_question(self):
        refused = [q["q"] for q in QS if q["kind"] == "answer" and rag.abstain(self.idx.search(q["q"], 6))]
        self.assertEqual(refused, [])

    def test_the_gate_refuses_clearly_unrelated_questions(self):
        for q in ("What is the capital of France?", "What software license is the project released under?",
                  "Which Kubernetes cluster does the project deploy to?"):
            self.assertTrue(rag.abstain(self.idx.search(q, 6)), q)

    def test_explaining_a_run_is_never_refused_by_the_gate(self):
        self.assertFalse(rag.abstain([], run_given=True))


class Verify(unittest.TestCase):
    SRC = {"S1": "Outputs differing: 0 / 4,000,000 draws. 14.98% of pre-snap values differ between the fused and unfused builds.",
           "S2": "The mechanism uses a correctly rounded logarithm."}

    def test_a_faithful_answer_passes(self):
        v = rag.verify("- 14.98% of pre-snap values differ [S1].\n- 0 of 4000000 outputs differ in the fused and unfused builds [S1].", self.SRC)
        self.assertTrue(v["ok"], v)

    def test_an_invented_number_is_flagged(self):
        v = rag.verify("- 17.5% of pre-snap values differ between the fused and unfused builds [S1].", self.SRC)
        self.assertEqual(v["bad_numbers"], ["17.5"])
        self.assertFalse(v["ok"])

    def test_thousands_separators_do_not_cause_false_alarms(self):
        self.assertEqual(rag.verify("- 0 / 4000000 outputs differ in the fused and unfused builds [S1].", self.SRC)["bad_numbers"], [])

    def test_a_citation_that_does_not_exist_is_flagged(self):
        v = rag.verify("- 14.98% of pre-snap values differ between the fused and unfused builds [S9].", self.SRC)
        self.assertEqual(v["bad_citations"], [9])

    def test_an_uncited_sentence_the_sources_do_not_support_is_a_hard_flag(self):
        v = rag.verify("- Quantum entanglement dominates astronomical measurements everywhere.", self.SRC)
        self.assertTrue(v["weak"] and not v["ok"])

    def test_an_uncited_but_supported_sentence_is_only_a_soft_note(self):
        """The first draft that was wrongly thrown away: correct, but the citation was missing."""
        v = rag.verify("- The fused and unfused builds differ in pre-snap values for 14.98% of draws.", self.SRC)
        self.assertTrue(v["ok"], v)
        self.assertTrue(v["uncited"])

    def test_a_citation_after_the_full_stop_belongs_to_the_sentence_before(self):
        v = rag.verify("The pre-snap values differ between the fused and unfused builds for 14.98% of draws. [S1]", self.SRC)
        self.assertTrue(v["ok"] and not v["uncited"], v)

    def test_code_blocks_and_lead_ins_are_not_claims(self):
        v = rag.verify("[S1] shows the result:\n\n```\nquantum entanglement dominates astronomical measurements\n```\n", self.SRC)
        self.assertTrue(v["ok"], v)

    def test_a_sentence_unrelated_to_its_cited_source_is_flagged(self):
        v = rag.verify("- Quantum entanglement dominates astronomical measurements globally [S2].", self.SRC)
        self.assertTrue(v["weak"])

    def test_refusing_is_recognised_and_is_not_an_error(self):
        v = rag.verify("I can't answer that from the available sources.", self.SRC)
        self.assertTrue(v["abstained"] and v["ok"])

    def test_numbers_from_the_question_are_allowed(self):
        self.assertEqual(rag.verify("- At B=100 the fused and unfused builds differ [S1].", self.SRC, "what happens at B=100")["bad_numbers"], [])


class WebAllowlist(unittest.TestCase):
    def test_only_allowlisted_https_hosts_are_fetched(self):
        for bad in ("http://gcc.gnu.org/x", "https://evil.example/x", "https://gcc.gnu.org.evil.example/x", "file:///etc/passwd"):
            with self.assertRaises(ValueError, msg=bad):
                rag.fetch(bad)

    def test_a_redirect_off_the_allowlist_is_refused(self):
        h = rag._Allow()
        with self.assertRaises(urllib.error.URLError):
            h.redirect_request(None, None, 302, "x", {}, "https://evil.example/")

    def test_html_becomes_sectioned_text_without_scripts(self):
        md = rag.html_to_markdown("<html><head><title>t</title></head><body><script>bad()</script><h2>Opts</h2><p>-ffp-contract=fast is the default</p></body></html>")
        self.assertIn("## Opts", md)
        self.assertIn("-ffp-contract=fast", md)
        self.assertNotIn("bad()", md)

    def test_arxiv_ids_cited_in_the_docs_are_found(self):
        self.assertIn("2607.27270", rag.cited_arxiv_ids(rag.load_project()))

    def test_a_failed_fetch_is_reported_not_invented(self):
        orig, rag.fetch = rag.fetch, lambda *a, **k: (_ for _ in ()).throw(OSError("offline"))
        orig_cache, rag.CACHE = rag.CACHE, ROOT / ".build" / "rag-web-test-empty"
        try:
            notes = []
            self.assertEqual(rag.load_web([], notes), [])
            self.assertTrue(notes and all("Could not fetch" in n for n in notes))
        finally:
            rag.fetch, rag.CACHE = orig, orig_cache


class Ask(unittest.TestCase):
    """The pipeline with the model stubbed out."""

    def run_ask(self, replies, question="How fast is ZivSnap per draw?", run=None):
        calls = []

        def chat(model, msgs):
            calls.append(msgs)
            yield replies[min(len(calls), len(replies)) - 1]
        orig, ai._chat = ai._chat, chat
        try:
            return list(ai.ask(question, run or {}, "stub")), calls
        finally:
            ai._chat = orig

    def test_a_grounded_answer_is_accepted_without_repair(self):
        ev, calls = self.run_ask(["- ZivSnap takes about 9.1 ns per draw in the fast path [S1]."])
        v = next(e for e in ev if e["type"] == "verify")
        self.assertEqual(len(calls), 1)
        self.assertTrue(v["ok"] or v["bad_numbers"] == [], v)

    def test_a_missing_citation_alone_does_not_trigger_a_rewrite(self):
        """Regression: correct answers were being rewritten into refusals over formatting."""
        ev, calls = self.run_ask(["ZivSnap takes about 9.1 ns per draw in the fast path of the certified mechanism."])
        self.assertEqual(len(calls), 1)
        self.assertFalse(any(e["type"] == "retry" for e in ev))

    def test_an_invented_number_triggers_one_repair_and_the_repair_is_what_is_kept(self):
        ev, calls = self.run_ask(["- ZivSnap takes 777 ns per draw [S1].", "I can't answer that from the available sources."])
        self.assertEqual(len(calls), 2)
        self.assertIn("777", calls[1][-1]["content"])           # the model is told what was wrong
        self.assertTrue(any(e["type"] == "retry" for e in ev))
        self.assertTrue(next(e for e in ev if e["type"] == "verify")["abstained"])

    def test_the_gate_refuses_without_calling_the_model(self):
        ev, calls = self.run_ask(["should never be used"], question="What is the capital of France?")
        self.assertEqual(calls, [])
        self.assertEqual("".join(e.get("text", "") for e in ev if e["type"] == "token"), rag.ABSTAIN_TEXT)
        self.assertTrue(next(e for e in ev if e["type"] == "verify")["gate"])

    def test_the_sources_are_sent_to_the_page_for_the_user_to_check(self):
        ev, _ = self.run_ask(["- ZivSnap takes about 9.1 ns per draw [S1]."])
        items = next(e for e in ev if e["type"] == "sources")["items"]
        self.assertTrue(items and items[0]["id"] == "S1" and items[0]["text"])

    def test_explaining_a_run_puts_the_run_first(self):
        run = {"target": "probe", "compilers": [{"name": "X", "ok": True, "secs": 1.0, "out": ["0 / 4,000,000 outputs differ"]}], "log": "outputs differing : 0 / 4000000"}
        ev, _ = self.run_ask(["- No outputs differ [S1]."], question="", run=run)
        items = next(e for e in ev if e["type"] == "sources")["items"]
        self.assertEqual(items[0]["origin"], "run")


if __name__ == "__main__":
    unittest.main()
