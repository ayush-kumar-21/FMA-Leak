# A 10-minute demo that stays on the claim

Run `make app` (or `make graph`) and use the Run buttons; every number below comes from `make reproduce`.

1. **The question (1 min).** Differential privacy adds noise; its proof assumes particular rounding. Compilers fuse
   `a*b+c` into one instruction (FMA) at plain `-O2`. Can that break the proof?
2. **The hypothesis, tested and refuted (3 min).** Run `make probe`, then `make signed`. FMA is emitted by default; it changes
   the value just before the final rounding in about 15% of draws (14.98%); it changes **0 of 4,000,000** final outputs;
   and the fused result is never less accurate than the unfused one (0 of 200,000). Fusing removes a rounding, so it stays
   inside the error the proof allows.
3. **The criterion (2 min).** A transformation is safe iff it does not *increase* per-operation rounding error: the sign
   matters, which accuracy tools that measure `|error|` do not see. Run `make matrix` and the compiler dropdown to show
   which compilers fuse and from which `-O` level (Apple clang from `-O0`, GCC from `-O2`).
4. **Measuring it exactly (1 min).** `make oracle`: the privacy loss of the compiled binary, computed exactly rather than
   sampled, because the event that matters has probability about 1e-16 per draw.
5. **ZivSnap (2 min).** `make certified` and `make bench`: output identical across builds, exact ε flat as B grows, about
   160x faster than the reference mechanism. Measured, not proved.
6. **What is not shown (1 min, say it first).** Measured on Apple Silicon only (x86 and x87 untested here); ZivSnap's
   B-independence is observed at four parameter points; the disclosure drafts are unsent.

Questions to expect: "what is new?" (the signed criterion, the exact oracle, ZivSnap; the differential-compilation method
itself is BMOA, arXiv:2607.27270), "was the hypothesis wrong?" (yes, and that is the result).
