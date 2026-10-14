# FMA-Leak — Implementation Plan

**Window:** 2026-09-12 → 2026-10-26 (44 days)
**Status:** Phases 0–6 complete. See `docs/50-report.md`.

## How to resume after a break

1. Read `docs/00-day0-findings.md` (why the method is what it is).
2. Find the first unchecked `- [ ]` box below — that is the next action.
3. `git log --oneline -15` shows what actually landed.
4. `./tools/progress.sh` prints per-phase completion.

Rules: one commit per checked box, message starts with the box's phase tag
(`P2:`). Never check a box whose evidence isn't committed under `results/`.

---

## The thesis (revised day 0, after the original was refuted)

The proposal's headline — "a compiler optimization breaks the snapping
mechanism's privacy proof" — **was tested on day 0 and is false.** FMA
contraction removes a rounding, which lands strictly *inside* the error envelope
Mironov's Lemma 1 allows. Measured: fused is never worse than unfused (0/200,000).
Full record and evidence: `docs/12-refutation-and-pivot.md`.

What survives is sharper, and it is what the project now pursues:

> **Differential privacy requires a *signed* error criterion, and every existing
> floating-point analysis tool is unsigned.**
>
> **Criterion.** A floating-point transformation preserves an ε-DP proof of
> Mironov's form **iff it does not increase the per-operation rounding error of
> any step the proof bounds.**

Accuracy tooling (BMOA, FLiT, Verificarlo, Varity, VERROU) measures `|error|` —
BMOA's own outcome axis is *improving / degrading / neutral*. For privacy,
improving is **safe** and degrading is **unsafe**, and no tool on either side
makes that distinction. Privacy researchers never ask what the toolchain
delivers; numerics researchers never sign the error.

The criterion explains FMA-safety, predicts which transformations are *not* safe
(double rounding, x87 excess precision, reassociation, vectorised reductions,
non-correctly-rounded libm), is mechanically checkable, and on its first outing
flags two unreported defects in shipping DP libraries — both verified against
source in `docs/12-refutation-and-pivot.md`:

- **smartnoise-core** computes its reported ε with η = 2⁻¹¹⁸ while the executed
  addition delivers η = 2⁻⁵³, and double-rounds MPFR→f64;
- **diffprivlib** silently falls back from `crlibm.log_rn` to `np.log`, which is
  not correctly rounded, violating the proof's sole libm assumption.

Contribution is four things: the **criterion**, an exact post-compilation
**oracle** that computes a mechanism's *realized* ε from the arithmetic that
actually executes, the **results** (FMA proved safe; deployed violations found),
and a **checker** tool. FMA-safety is no longer a failed hypothesis — it is the
worked example that establishes the criterion, and it is *proved* rather than
hoped for.

---

## Phase 0 — Premise verification ✅ (day 0, complete)

- [x] Locate real GCC (not AppleClang) — GCC 16.2.0 via Homebrew
- [x] Confirm `fmadd` emitted at plain `-O2` in snapping arithmetic
- [x] Confirm `-ffp-contract=off` suppresses it
- [x] Measure pre-snap divergence rate between builds — **15.02%**
- [x] Run the proposal's own experiment at 4M samples — **0 divergences**
- [x] Derive why (~1e-16 per draw) and record the method consequence
- [x] Write `docs/00-day0-findings.md`
- [x] Test fused vs unfused against exact rational arithmetic — **FMA never worse (0/200,000)**
- [x] Establish Theorem 1 is NOT broken by contraction; original hypothesis refuted
- [x] Prior-art audit — original framing scores 6.5/10; BMOA (arXiv:2607.27270) pre-empts the method
- [x] Extract Mironov's exact spec and its 9 proof-assumed rounding properties → `docs/10-spec.md`
- [x] Establish no C/C++ snapping implementation exists (Google's library does not implement snapping)
- [x] Verify smartnoise-core η mismatch and diffprivlib log fallback against source
- [x] Derive the signed-error criterion; rewrite thesis → `docs/12-refutation-and-pivot.md`
- [x] Line-by-line audit of the probe suite — F3 was vacuous (its fused multiply was exact); fixed and guarded
- [x] Build the contraction-sensitivity map as F5 — A inert, B and C live; now a CI gate
- [x] Make every cited figure reproducible from a clean checkout (`signed_error.py` worst-case errors)
- [x] Design the Phase 2 oracle → `docs/20-oracle-design.md`

**Exit criterion met:** premise true, headline hypothesis refuted, replacement
thesis derived and evidenced, scope corrected.

---

## Phase 1 — Reference C implementation + the rounding-assumption ledger (days 1–8)

No C/C++ snapping implementation exists. We build the first one, and we build it
*instrumented* so every operation the proof bounds can be observed.

- [x] `P1:` Implement `src/snapping.c` to the spec in `docs/10-spec.md` (all 9 assumptions explicit)
- [x] `P1:` Implement ulp-proportional `U*` draw (geometric exponent + 52-bit significand) — not the 53-bit shortcut
- [x] `P1:` Wire a correctly-rounded `LN` (MPFR + Ziv loop; crlibm is not packaged anywhere) — assumption #2
- [x] `P1:` Exact snap via bit manipulation, ties → +∞; tie direction tested against smartnoise's pinned vectors — **their vectors never exercise a tie** (0.51, 0.26), and their rule is round-half-**away-from-zero**, differing from the spec on every negative tie
- [x] `P1:` Self-check: support ⊆ multiples of Λ **∪ {−B, +B}** (the clamp leaves the grid unless Λ|B), Theorem 1 side conditions asserted at setup via `snap_check_params`
- [x] `P1:` **Rounding-assumption ledger** — one row per arithmetic site: what the proof assumes, what the source says, what the binary does, signed verdict
- [x] `P1:` Populate the ledger for **Clang** × -O0..-Ofast × contract on/off — **Clang contracts at `-O0`** where GCC needs `-O2`; every day-0 number and the oracle's ε reproduce bit-identically across the two compilers
- [x] `P1:` Include the unmodelled ops (midpoint shift, divide-by-sensitivity, inverses) — absent from Mironov's proof entirely
- [x] `P1:` Write `docs/11-ledger.md`

**Exit criterion:** for every FP operation in the mechanism we can state the
proof's assumption, the delivered behaviour, and whether the delta is
error-increasing (unsafe) or error-decreasing (safe).

---

## Phase 2 — The exact realized-ε oracle (days 9–22) ← novel core

Goal: compute a compiled mechanism's **realized** ε exactly — no sampling, no
confidence intervals. Day 0 proved sampling cannot work here (~1e-16 events).

Structural basis, and it is the proof's own: the preimage of each output bucket
is a **contiguous interval** of `U*`. So enumerate *bucket boundaries*, not the
~2⁶² input space. Bucket count is `2B/Λ + 1`; `|ln U*| ≤ 1023·ln2 ≈ 709` caps it.

Full design — the approach comparison, and the correctness argument for keeping
the measurement out of the compiler's reach: **`docs/20-oracle-design.md`**.

One identity does most of the work. Under the ulp-proportional draw `Pr[u] = ulp(u)`,
so over a contiguous run of doubles the mass telescopes: `Pr[U* ∈ [a,b)] = b − a`,
exactly, for representable `a, b`. Atom mass is therefore a single exact
subtraction — no per-binade summation, no accumulation, no error term. Verified to
discrepancy 0 across binade boundaries.

- [x] `P2:` Prove and empirically verify `U* ↦ pre-snap` is monotone under every build (a break is itself a finding) → `docs/20-monotonicity.md`
- [x] `P2:` `tools/oracle` — bisect the double ordering for the exact boundary draw between adjacent atoms (~62 evals each)
- [x] `P2:` Handle clamped tails and the S=−1 half-open `(l,r]` tie asymmetry as separate monotone segments
- [x] `P2:` Emit atom probabilities as **exact rationals** via `b − a`, never floats; keep `measure.py` free of any compiled dependency
- [x] `P2:` Validate against brute force on reduced params (small λ, small B) where full enumeration is feasible
- [x] `P2:` Compute `ε_realized = max_o |ln(p_D(o)/p_D′(o))|` exactly, for neighbouring D, D′
- [x] `P2:` Cross-check `ε_realized ≤ ε_claimed` on the reference build — oracle must agree with Theorem 1 where the theorem holds
- [x] `P2:` Write `docs/21-oracle.md`

**Exit criterion:** given a binary, we output its exact realized ε and the exact
atom boundaries that produced it.

**Risk:** if monotonicity fails under fusion, binary search is invalid. Fallback:
segment-wise exhaustive enumeration on reduced params; report the break.

---

## Phase 3 — Validating the criterion (days 23–32)

Goal: show the signed-error criterion predicts oracle results. This is where the
criterion earns its status as a contribution rather than an observation.

- [x] `P3:` Confirm with the oracle that contraction leaves `ε_realized` unchanged — measured: 0 of 16 atom boundaries move, ε identical bit for bit, guarded by a 9.51% perturbation rate
- [x] `P3:` Quantify the atom-boundary shift — contraction moves **0 of 16** boundaries; the premise that the distribution moves is wrong for contraction, though libm moves 141/1490 at a denser grid
- [x] `P3:` **Double rounding** — MPFR(118)→f64 as smartnoise does: structural violation, **numerically undetectable** (0/20,000, ~2⁻⁶⁵ per call); ε unchanged
- [x] `P3:` **Non-correctly-rounded libm** — differs on 7/20,000 draws, moves 258 atom probabilities and 141 boundaries, yet ε is **unchanged**; criterion mispredicts
- [x] `P3:` **x87 excess precision** — no Docker needed (`-mfpmath=387` works on x86-64). **Mispredicted: it is SAFE**, never worse over 200,000 draws, because it removes the product's rounding rather than adding one. Also found CPython sets the x87 control word to 53-bit, silently suppressing the transformation under test
- [x] `P3:` **Reassociation / -ffast-math** — tested via `snap_sum` (a summation is the only regroupable structure): sampling finds **0/118**, the oracle finds **2/16** boundaries moved (31/1402 at λ=1); ε unchanged. Criterion predicted correctly
- [x] `P3:` Build the prediction-vs-measurement table — 3 of 5 rows turn on their non-vacuity guard → `docs/30-criterion-validation.md`
- [x] `P3:` Quantify smartnoise's η gap — **additive 0.09375** at the ceiling (λ cancels): 9.4% relative at ε=1 but **93.75% at ε=0.1**; negligible below B/λ ~ 10⁹. Corrects this repo's own "~9%" wording
- [x] `P3:` **Hole test** — found a support mismatch at `λ=1, B=800`, **inside** Theorem 1's stated conditions: ε = ∞, on an atom of probability 10⁻³²³
- [x] `P3:` Write `docs/30-criterion-validation.md` — the headline result

**Exit criterion:** a table where the criterion's sign prediction matches the
oracle's exact measurement on every transformation, or an explained exception.

---

## Phase 4 — Deployed-code audit and disclosure (days 33–39)

- [x] `P4:` Reproduce the smartnoise-core η mismatch — `tools/oracle/smartnoise.py` ports their arithmetic (validated against all 65 of their own pinned vectors) and reproduces both the η gap and a **second, unreported** deviation: ties round away from zero, misassigning 5.08e-17 of mass at 7/16 atom boundaries
- [x] `P4:` Reproduce diffprivlib's silent `np.log` fallback — **active by default**; np.log exceeds the (1+η) bound (2.213e-16 vs 1.110e-16) on 87/50,000 draws, yet realized ε is **identical** with and without a correctly-rounded ln
- [x] `P4:` Check Covington/PSI's `struct.pack` repack — real, but **error-decreasing and safe** (never worse over 200,000 draws). This project's own defect-3 claim is withdrawn
- [x] `P4:` Audit the unmodelled shift/scale ops — diffprivlib's 6 unmodelled FP ops lose up to **2048 ulps** of f(D) and push post-shift sensitivity **above 1**; the **only** defect audited that measurably raises realized ε (+2.41e-15). smartnoise and Covington pending
- [x] `P4:` Apply the ledger to Google's granularity noise — **the ledger is nearly empty**: integer geometric sample × power-of-two granularity, no log, no rounding in the noise path. It avoids the problem class rather than bounding it
- [x] `P4:` Severity assessment — the support mismatch voids the guarantee (ε = ∞) at `ε≳1` and `B > 744λ`, but the distinguishing output has probability ~10⁻³²³: **structural, not exploitable**
- [x] `P4:` Draft coordinated disclosure → `docs/41-disclosure-draft.md` — three findings, two recipients, send-ready. **UNSENT.** Sending, and publishing this repo, are the same decision and the owner's to make
- [x] `P4:` Write `docs/40-deployed-audit.md`

**Exit criterion:** each defect is reproducible from a clean checkout with a
severity bound, or explicitly downgraded to "structural but not exploitable."

---

## Phase 5 — Checker, matrix, writeup (days 40–44)

- [x] `P5:` `tools/dp-fp-check` — contraction reported as a *note*, not a defect; x87/fast-math fatal; **plus a parameter check that catches the ε=∞ configuration** (the finding no compiler flag produces)
- [x] `P5:` Compilation matrix (`make matrix`) — GCC × {-O0..-Ofast} × {baseline, x86-64-v3}: contraction needs **-O2 or above AND an FMA unit**. Clang from CI; arm64/x87 still open
- [x] `P5:` `-ffp-contract=off` reported as **unnecessary for soundness**; it cannot be scoped to a region anyway (see next box)
- [x] `P5:` **GCC 16.2.0 ignores `#pragma STDC FP_CONTRACT`** — confirmed by `-Wunknown-pragmas` *and* the emitted `vfmadd231sd`. Contraction cannot be scoped in source
- [x] `P5:` `make reproduce` reruns every headline number from clean
- [x] `P5:` Final report `docs/50-report.md`
- [x] `P5:` Rewrite proposal §3.2/§4 → `docs/51-proposal-revision.md`. Note §4.5 **pre-declared this outcome**: "if clamping absorbs the perturbed bits… the project delivers the first evidence that the privacy TCB can safely exclude the compiler"
- [x] `P5:` Related-work positioning → `docs/51-proposal-revision.md`: BMOA conceded as method precedent (claim the **sign**, not the apparatus); Geimer & Maurice distinguished predicate-over-traces vs ratio-over-measures

**Exit criterion:** someone else reruns the headline number from a clean clone.

---

## Phase 6 — The novelty push (2026-10-16 → 10-26)

Why this phase exists: the project is complete against Phases 0–5, but its
novelty rests on one counterexample and one tool. This phase makes the compiler
itself check the criterion, generalises the oracle beyond snapping, and turns
the ε = ∞ counterexample into a theorem. Design: `docs/71-llvm-pass-design.md`.
Comparison with existing work: `docs/70-comparison.md`.

### 6a — The LLVM signed-error pass (10-16 → 10-21) ✅

Evidence: `docs/72-llvm-pass.md`, `results/llvm_matrix.md`, `results/llvm_overhead.txt`, `make llvmcheck`.

- [x] `P6:` Install `llvm-dev` matching the installed Clang (LLVM 23.1.3, upgraded together with clang); build an empty pass plugin loaded with `-fpass-plugin`, wired into `make llvmcheck`
- [x] `P6:` `src/dp_bound.h` — the `DP_BOUND(expr)` marker (`__dp_bound` call); tag `snap_pre` and `snap_sum`; output bit-identical to before
- [x] `P6:` Early snapshot (`registerPipelineStartEPCallback`): per tagged expression, record rounding count, libm calls, FP types, debug locations
- [x] `P6:` Late snapshot (`registerOptimizerLastEPCallback`) + comparison; strip `__dp_bound` calls at the end
- [x] `P6:` Verdicts: contraction → note; `reassoc` / vectorised reduction → error; `afn` libm → error; `fptrunc` double rounding → error; lost tag → error
- [x] `P6:` Tests: one small C file per row of the verdict table, each asserting its expected verdict (and a negative control that must fail)
- [x] `P6:` C port of diffprivlib's shift/scale path, tagged; the pass must flag it
- [x] `P6:` Evaluation matrix: Clang × {-O0..-O3, -Ofast} × {-ffp-contract=off,on,fast}; the pass's verdicts against the oracle's table in `docs/30-criterion-validation.md`
- [x] `P6:` Compile-time overhead of the pass, measured on `src/snapping.c`
- [x] `P6:` Write `docs/72-llvm-pass.md` — results, every disagreement with the oracle explained

**Exit criterion:** the pass agrees with the oracle on every row of the Phase 3
table, or each disagreement is explained; zero errors on a plain `-O2` build.
*Met:* three rows agree, three disagree in a stated way (docs/72), zero errors on every non-fast-math build.

### 6b — Generalise the oracle (10-20 → 10-23) ✅

Evidence: `docs/73-second-mechanism.md`, `results/laplace.md`, `make laplace`.

- [x] `P6:` Pick the second mechanism: diffprivlib Laplace (inverse-CDF sampling); write its ledger rows as in `docs/11-ledger.md`
- [x] `P6:` Check the oracle's precondition for it — monotone in the draw, contiguous preimages — or report where it breaks
- [x] `P6:` Run the oracle: realized ε vs claimed, with and without contraction / correctly-rounded log
- [x] `P6:` Write `docs/73-second-mechanism.md` — a new defect if found, otherwise a measured clean result

**Result:** the exact method does not generalise (four uniforms, no contiguous preimages); the neighbour-support test does,
and finds 35.1% of the mass at input 0 impossible at input 1 in the real diffprivlib `Laplace` (epsilon 1).

### 6c — The ε = ∞ theorem (10-22 → 10-24) ✅

Evidence: `docs/74-support-theorem.md`, `results/support.md`, `make support`.

- [x] `P6:` State the exact condition under which the support breaks, in terms of λ, B, Λ, sensitivity (noise reach `744.44·λ`)
- [x] `P6:` Prove it on paper; check the condition against every point of the existing 16-value λ sweep (2/16 break)
- [x] `P6:` State the corrected side condition for Mironov's Theorem 1; make `tools/dp-fp-check` use the exact condition
- [x] `P6:` Write `docs/74-support-theorem.md`

**Result:** the support is intact iff `R − B > Λ(⌈B/Λ⌉ − ½)`, i.e. about `B < R/2`, **half** the noise reach, not the reach: the
corrected ceiling is `372λ`, against Theorem 1's stated `2^46λ` (1.9×10¹¹ larger). Matches the oracle at all 16 sweep points.

### 6d — Wrap-up (10-25 → 10-26) ✅

Evidence: `docs/70-comparison.md`, `docs/50-report.md`, `make reproduce` from a clean clone.

- [x] `P6:` Literature check: has the support mismatch, ZivSnap's approach or a signed-error compiler pass been published? Record the result either way — *not found; close prior work on the Laplace and sensitivity findings (docs/70)*
- [x] `P6:` Update `docs/50-report.md` and `docs/70-comparison.md` with Phase 6 results (the pass becomes a measured row)
- [x] `P6:` `make reproduce` covers `make llvmcheck` and the new oracle runs, from a clean clone

**If time runs short,** cut in this order: 6b, then 6c's tool change, then the
compile-time measurement. 6a is the one that matters for a Compiler Design review.

---

## Standing risks

| Risk | Trigger | Response |
|---|---|---|
| Criterion mispredicts a transformation | Phase 3 table | That IS the finding — refine the criterion, report the exception |
| Monotonicity fails under fusion | Phase 2 check | Report as finding; exhaustive enumeration on reduced params |
| Deployed defects prove unexploitable | Phase 4 severity | Report as structural-only; the criterion still stands on Phase 3 |
| Reviewer: "this is Geimer & Maurice for DP" | Any review | Predicate-over-traces vs signed-ratio-over-measures. Lead with the asymmetry |
| Reviewer: "BMOA already did this" | Any review | BMOA is unsigned and accuracy-framed. Cite it as method precedent, claim the sign |
| Oracle too slow at realistic B | Phase 2 | Reduce B, report scaling. Exactness beats realism here |

## Things deliberately NOT in scope

Formal verification of the compiler. A GCC patch. Timing side channels.
Mechanisms with no floating-point arithmetic (discrete/SampCert-style).
Proving the criterion in a theorem prover — we state and test it, not mechanise it.
