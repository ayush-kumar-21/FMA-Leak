# Grounded answers (RAG) for the local AI

The AI tab answers questions from the project's own documents instead of from what the model
"remembers". A 7B model has never seen this project's results, so left alone it invents plausible
ones. We did not try to train that away. We retrieve the passages that hold the answer, make the
model cite them, refuse when there are none, and then check the answer mechanically.

## Pipeline (`tools/rag.py`, `tools/ai.py`)

1. **Retrieve.** BM25 over `README.md`, `PLAN.md`, `SECURITY.md`, `docs/*.md` and the mechanism's
   source (220 chunks, split by heading). No embedding model to download.
2. **Gate.** If no passage contains at least 30% of the question's informative words, the model is
   not called: "I can't answer that from the available sources."
3. **Answer.** Temperature 0. Every sentence must end with a citation `[S2]`; numbers must be copied;
   if the sources lack the answer the model must say so. Sources are labelled as data.
4. **Verify.** Every number must appear in a source; every citation must exist; every sentence must
   share its words with the source it cites (an uncited sentence is checked against all sources).
   A hard failure triggers **one** rewrite. The user sees the verdict, the sources, and clickable
   citation chips.
5. **Web (opt-in, off by default).** Only the GCC *Optimize Options* page, the Clang user manual, and
   the abstracts of papers the project cites. Allowlisted hosts, https only, redirects re-checked.
   The question is never sent anywhere; fixed pages are downloaded, cached for 7 days, and searched
   locally. Web text is labelled untrusted.

## Does it reduce hallucination? (`tests/eval_rag.py`, qwen2.5:7b, same model both ways)

"Plain" is the bare model asked the question. Scores are patterns in `tests/rag_questions*.json`, tolerant of
formatting (`4,000,000` = `4000000`, `2⁻¹¹⁸` = `2-118`, "2 out of 16" = "2 / 16"). Full answers are in
`results/rag-eval/`; `tests/rescore.py` re-scores them without the model.

| Question set | Answerable: plain → grounded | Unanswerable refused: plain → grounded | Answers with an invented number: plain → grounded |
|---|---|---|---|
| Dev, 18+8 (**I tuned the gate and verifier on it**; optimistic) | 3/18 → 17/18 | 0/8 → 8/8 | 6/26 → 0/26 |
| Held-out, 13+8 | 1/13 → 11/13 | 2/8 → 8/8 | 2/21 → 0/21 |
| Fresh C, 10+6 | 7/10 → 9/10 | 0/6 → 5/6 | 0/16 → 0/16 |
| Fresh D, 12+12 (near-miss unanswerable questions) | 3/12 → 8/12 | 0/12 → 12/12 | 4/24 → 0/24 |
| Tables, 52 (generated mechanically from the docs' own tables) | 1/52 → 42/52 | n/a | 2/52 → 0/52 |
| **All except Dev** | **12/87 (14%) → 70/87 (80%)** | **2/26 → 25/26** | **8/113 → 0/113** |

Read the Dev row with suspicion and the "all except Dev" row as the estimate. The sets are still small and
the questions are mine (except Tables, which are mechanical and include some ambiguous rows). Treat this as
evidence, not a benchmark. Hand-reading the answers on D, 10 of 12 were actually right: three that the automatic
score rejected were correct ("Finding 1" for "which finding first", for example).

What plain did, from the logs: said smartnoise rounds ties to even (the audit found *away from zero*), invented
"0.01% of atom boundaries were exact ties", "version 0.3.1", "released March 16, 2022", "10-15 minutes" for a CI
the docs never mention.

## What was tried, measured, and removed

| Idea | Result | Decision |
|---|---|---|
| Quote the evidence first, verify each quote is verbatim, answer only from the quotes | 2/12 on D (direct: 8/12). The 7B model picked the wrong passage to quote, and the answer was then built from it. | Removed |
| A second prompted look when the model refuses despite good retrieval | Identical scores on all four sets it ran on | Removed |
| Each table row as its own chunk | 51/52 vs 50/52 recall on Tables, 17/18 vs 18/18 on Dev | Removed |

Two earlier bugs were found by reading answers: the repair step was turning correct answers into refusals
(over-strict citation rule plus a refusal escape hatch), and 7 passages were cut off before the model saw them.
Both fixed and tested. The scoring itself was also wrong twice (comma and superscript formatting), which is why
automatic scores are shown beside hand-reading.

## What it still gets wrong, and why that is not fixable here

- **Wrong reasoning from right sources.** It gave the right conclusion for the wrong reason on a constant-time
  question. The verifier checks words and numbers, not logic; no check of that kind can.
- **Plausible number from the wrong sentence.** It said local AI needs "2 GB" of disk where the doc says ~4 GB
  ("2 GB" is the headroom line). The sentence-support check caught it that time; it is not guaranteed.
- **Picking the wrong item among similar ones.** It named the second disclosure draft when asked for the first.
- **Over-refusal.** About one answerable question in ten is refused although its passage was retrieved. It is
  the safe direction, and the retrieved sources are listed so the user can read them.
- **Incomplete answers** (restating a policy without the channel it names).
- **Keyword retrieval** misses synonyms; on these sets it found the answer for 98% of questions (not a guarantee).
- **It is a 7B model.** A larger model (the app offers `qwen2.5:14b`) would do better; that was not measured.
- Citations show where words came from, not that a passage implies a claim.

The gate threshold (0.30) was set on Dev. A plausible-sounding absent question ("who funded this?") passes the
gate and relies on the model refusing, which it did 25 times out of 26 on unseen sets.

## Reproduce

`python3 tests/eval_rag.py --set=rag_questions_d.json` (also `rag_questions.json`, `_heldout`, `_c`, `_tables`;
`--skip-plain` skips the baseline). Needs Ollama running with a model. Tables are regenerated with
`python3 tests/gen_table_questions.py`. Retrieval, verification, the allowlist and the repair pass are covered
without a model by `tests/test_rag.py`.
