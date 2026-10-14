# FMA-Leak — Final Report

What the project set out to show, what it actually found, and what survives
review.

> **Contains an unreported defect in IBM diffprivlib.** Coordinated disclosure
> precedes publication; see `docs/40-deployed-audit.md`. Making this repository
> public would publish it.

## One paragraph

The project began with the claim that a compiler optimization enabled by default
breaks the privacy proof of the snapping mechanism. **That claim is false, and we
refuted it on day 0.** What replaced it is a criterion for when a floating-point
transformation preserves a DP proof, an exact method for measuring a compiled
mechanism's realized ε, and — found by that method — a parameter regime in which
Mironov's mechanism is **not ε-DP for any finite ε**, inside the side conditions
his own theorem states, reproducible in a shipping IBM library.

## What was refuted, and by whom

The proposal's headline: *"a compiler optimization enabled by default breaks the
privacy proof of the mechanism the DP community adopted specifically to fix
floating-point vulnerabilities."*

Mironov's Lemma 1 bounds each operation's relative error **above**, by `(1+η)`.
FMA contraction removes a rounding, so it delivers *less* error — strictly inside
the envelope. A proof bounded by `error ≤ X` is not broken by delivering
`error < X`.

Measured, 200,000 draws against exact rational arithmetic: fused was **never**
worse. Worst relative error `1.110e-16` fused against `2.198e-12` unfused.

Three further corrections to the original framing, all from measurement:

| proposal claimed | measured |
|---|---|
| "Clang defaults to off" | Clang contracts by default since v14 (`-ffp-contract=on`) |
| "a GCC build is already affected" | **baseline x86-64 never contracts at any `-O`**; needs `-march=x86-64-v3`+ or arm64 |
| "snapping is deployed in Google's DP library" | it is not — Google uses granularity / discrete-geometric |

And the method itself was not novel: BMOA (arXiv:2607.27270, six weeks prior)
already does binary-level paired-ablation attribution.

## The criterion, and the refinement measurement forced

> **Criterion.** A floating-point transformation preserves an ε-DP proof of
> Mironov's form **iff it does not increase the per-operation rounding error of
> any step the proof bounds.**

Accuracy tooling — BMOA, FLiT, Verificarlo, Varity, VERROU — measures `|error|`.
For a proof of the form `error ≤ bound`, the *sign* decides everything:
error-decreasing is safe, error-increasing is not. Neither literature signs it.

Phase 3 put the criterion against the oracle, and **two of its predictions
failed**:

| transformation | criterion | perturbs values? | boundaries moved | ε | verdict |
|---|---|---|---|---|---|
| FMA contraction | safe | 9.51% | **0 / 16** | unchanged | **correct** |
| x87 excess precision | unsafe | 9.14% | **0 / 16** | unchanged | **mispredicted — safe** |
| reassociation `-ffast-math` | unsafe | in the summation | **2 / 16** | unchanged | **correct** |
| non-correctly-rounded libm | unsafe | 7/20,000 | 141 / 1490 | unchanged | proof only |
| double rounding MPFR(118)→f64 | unsafe | 0/20,000 | — | unchanged | structural only |
| unmodelled shift/scale | unsafe | — | — | **+2.41e-15** | **correct** |

Read down the *boundaries moved* column and the criterion sorts correctly by
direction: the error-**decreasing** transformations move nothing, the
error-**increasing** ones move boundaries. Read down the ε column and only one
row moves at all — the unmodelled shift, which perturbs the input rather than
the noise, and so is not absorbed by the snap.

The x87 row is the instructive misprediction. "Excess precision" is unsafe where
it *adds* a second rounding to one result, and safe where it *removes* an
intermediate rounding from a multi-operation expression. In `cf + sl·ln(U)` it
does the latter — structurally an FMA — so it is never worse: 29,628 draws of
200,000 strictly closer to exact, **0** worse. The criterion must be applied to
the expression as compiled, not to the transformation's name.

The refinement, which is the honest form of the contribution:

| | |
|---|---|
| proof assumption violated | Theorem 1 no longer **applies** to that build |
| realized ε increased | the mechanism actually **leaks more** |

**The first does not imply the second.** Snapping's absorption is strong enough
that a 1-ulp perturbation almost never changes which side of a snap boundary a
value falls on. The criterion is correct about *proofs*; it is not a predictor of
realized ε, and must not be sold as one.

## The method

An exact post-compilation oracle: given a compiled shared library and a
neighbouring dataset pair, the ε that binary realizes — no sampling, no
confidence intervals, no floating point in the measurement path.

It works because of two facts:

1. **The preimage of each output atom is a contiguous interval of `U*`** — the
   structure Mironov's own proof relies on. So enumerate atom boundaries (~62
   bisection steps each), not the ~2⁶² input space.
2. **Atom mass is a subtraction.** Under the ulp-proportional draw `Pr[u] =
   ulp(u)`, which telescopes: `Pr[U* ∈ [a,b)] = b − a`, exactly. No per-binade
   summation, no accumulation, no error term.

`measure.py` never imports `probe.py`, so every reported number is an
unbounded-integer `Fraction`. An oracle whose own arithmetic could be contracted
cannot be trusted about contraction.

Cost: ~2,000 library calls for a complete exact ε; the suite runs in ~1 second.
**Independent of how rare the privacy-relevant event is** — which is the whole
reason it works where sampling cannot.

## The result that matters most

**Mironov's Theorem 1 side conditions permit parameters at which the mechanism is
not ε-DP for any finite ε.**

The noise is `λ·LN(U*)` and `U*` cannot be below `2⁻¹⁰⁷⁴`, so it cannot reach
past `744.44·λ`. Beyond that the outer clamp never binds, the extreme output atom
is fixed by the noise, and **it shifts with `f(D)`**. If the snap grid `Λ` does
not absorb the sensitivity shift, an output reachable under `D` is impossible
under `D′`: the likelihood ratio is unbounded.

- `λ=1, B=800` satisfies `λ < B < 2⁴⁶λ` exactly — and has a support mismatch.
- The stated ceiling sits **~10¹¹ times** beyond where the support breaks.
- It is **not** a small-λ curiosity: swept over 16 values of λ at `Λ=16`,
  **2 of 16 (12%)** break, against `2·sensitivity/Λ = 12.5%` predicted.
- It **reproduces in IBM diffprivlib 0.6.6** through the public API:
  `Snapping(epsilon=1.0, sensitivity=1, lower=-800, upper=800)`.

> **Corrected in Phase 6 (docs/74).** `744.44·λ` is the ceiling for a dataset at the *centre* of the range. For
> datasets near `-B` the support already breaks at about **`372·λ`**: the exact condition is
> `R − B > Λ(⌈B/Λ⌉ − ½)`, and the stated ceiling is **1.9×10¹¹** times too generous, not 10¹¹ times. Every sentence
> above remains true as a statement about the pair it measured.

And no sampling method could ever have found it. The atom carrying the mismatch
has probability **~10⁻³²³**; its reciprocal overflows a double. Observing it once
would take 10³²³ draws — 10³¹⁰ years at 10⁶/s, against a universe age of 10¹⁰.
The oracle decides it in milliseconds.

**Severity: structural, not exploitable.** DP is a worst-case guarantee, so a
mechanism admitting an impossible-under-`D′` output fails the definition however
rare that output is. But no adversary can reach it. Real, worth fixing, not an
emergency. The fix is a parameter check, and it belongs in the mechanism rather
than in any one library — `tools/dp-fp-check` implements it.

## Deployed code

**IBM diffprivlib 0.6.6**, installed from PyPI and audited against the ledger:

| | |
|---|---|
| η constant | **correct** — `np.finfo(float).epsneg` = `2⁻⁵³`, Mironov's η |
| snap tie direction | **correct**, 0 mismatches / 12 — `value % lambda_` with Python's floored modulo resolves ties upward, including for negatives |
| one multiply, one add | **correct** |
| `crlibm` fallback | **violated** — active by default; `np.log` exceeds the `(1+η)` bound by 2× on 0.174% of draws |
| realized ε with vs without | **identical** (`0.09999999999998753`) |
| support mismatch | **present** at accepted parameters |

**smartnoise-core**: `redefine_epsilon` inverts the bound with `η = 2⁻¹¹⁸` while
executing an f64 add delivering `2⁻⁵³`. The gap is **additive 0.09375** at the
theorem's ceiling — 9.4% relative at `ε=1` but **93.75% at `ε=0.1`**. Below
`B/λ ≈ 10⁹` it is under 1e-9 and irrelevant. (This corrects our own earlier
"~9%" wording, which held only at `ε=1`.)

## Compilation facts

| compiler | arch | `-O0` | `-O1` | `-O2` | `-O3` | `-Ofast` |
|---|---|---|---|---|---|---|
| GCC 16.2.0 | baseline | no | no | no | no | no |
| GCC 16.2.0 | `x86-64-v3` | no | no | **YES** | **YES** | **YES** |
| Clang 22.1.8 | baseline | no | no | no | no | no |
| Clang 22.1.8 | `x86-64-v3` | **YES** | **YES** | **YES** | **YES** | **YES** |

Contraction needs an FMA unit; on baseline x86-64 `-ffp-contract=off` is a no-op.
But the compilers differ on *when*: GCC contracts only from `-O2`, while **Clang
contracts at `-O0`** — its `-ffp-contract=on` is applied in the frontend during
IR generation rather than as a backend optimisation. **A debug build is not a
contraction-free build under Clang.**

**The two compilers agree on every measured number.** Built with Clang, the whole
day-0 suite reproduces bit-identically (F2 `149,836/1,000,000`, F3 `473,223`
pre-snap with `0` output divergence, F5 `0/318/318`), and the oracle returns the
same exact rational for ε_realized. Contraction moves 0 of 16 atom boundaries
under both.

**GCC 16.2.0 ignores `#pragma STDC FP_CONTRACT`** outright
(`-Wunknown-pragmas`), confirmed by both the warning and the emitted
`vfmadd231sd`. Contraction cannot be scoped to a privacy-critical region in
source; it is a per-translation-unit flag or nothing. Since contraction is safe,
this matters only for anyone who was relying on the pragma for something else.

**`-ffp-contract=off` is unnecessary for soundness** and should be reported as
such rather than recommended by reflex.

## Phase 6: the compiler checks the criterion, and the oracle is pushed

**The LLVM pass (docs/71, 72).** `tools/llvm/DpBound.cpp` snapshots the arithmetic under each `DP_BOUND` tag at pipeline
start and at optimizer last, compares them, and gives a signed verdict: contraction is a note, a libm call a warning;
reassociation, approximate libm, double rounding, a lost tag and unmodelled operations are errors that fail the compile.
Twelve verdict cases with a negative control per unsafe row; **no error on any of the 12 non-fast-math cells** of the
clang × -O0..-O3 × -ffp-contract matrix, an error at `-Ofast`; compile-time cost **about +1 ms on 66 ms (+0.6 ms and +0.9 ms in two runs, under 1.5%)**; a
C port of diffprivlib's shift/scale path is flagged (4 + 3 roundings where the proof models none). It agrees with the
oracle on contraction, reassociation and double rounding, and differs on three rows, each explained: libm (IR cannot
prove a libm is not correctly rounded), `snap_pre` under fast-math (conservative: the pass cannot know S = ±1), and
x87 (not visible in IR).

**A second mechanism (docs/73).** The exact method does not carry over to diffprivlib's four-uniform `Laplace`
(a bucket's preimage is a 4-dimensional region: median 16 separate runs, snapping 1). The neighbour-support test does:
**35.1%** of the real library's mass at input 0 is impossible at input 1 at ε = 1 (7.2% at ε = 0.1); correctly rounded
log and cos change nothing; contraction raises it to 42.8%. **This is Mironov's attack and has close prior art
(docs/70); it is a measurement, not a discovery.**

**The ε = ∞ theorem (docs/74).** The support is intact iff `R − B > Λ(⌈B/Λ⌉ − ½)`, about `B < R/2`: the ceiling is
`372·λ`. It agrees with the oracle at all 16 sweep points and at new probes either side of the ceiling, and
`tools/dp-fp-check` now uses it.

**Literature (docs/70).** Seven searches found no publication of the support mismatch, ZivSnap's combination, a
signed-error criterion, or a compiler pass for a privacy proof. They found close prior work on the Laplace and
sensitivity findings (Holohan, Braghin & Suliman 2024; Haney et al. 2022; the sensitivity-underestimation paper), which
weakens those two claims. Abstracts only; not exhaustive.

## Claims made, and not made

Made:

- First exact, binary-level measurement of a DP mechanism's **realized** ε.
- A signed soundness criterion for FP transformations under DP, **with its
  limits measured** rather than asserted.
- FMA contraction proved safe — 0 of 16 atom boundaries move, ε identical as an
  exact rational.
- A support-mismatch regime inside Theorem 1's stated conditions, reproducible in
  shipping code, unreachable by any sampling method.
- The first C reference implementation of the snapping mechanism.
- (Phase 6) The exact ceiling on Mironov's side condition, `B ≈ 372·λ`, and a compiler pass that checks the signed
  criterion on tagged expressions.

Not made:

- (Phase 6) ~~"diffprivlib's `Laplace` leaks"~~ as a new finding: it is Mironov's attack, with a 2024 follow-up by the
  sampler's own authors (docs/70). It is a measurement.
- (Phase 6) ~~"The LLVM pass sees every transformation"~~: backend contraction and x87 excess precision are invisible
  to it.

- ~~"GCC breaks the snapping mechanism's proof."~~ Refuted here, by us.
- ~~"No one has studied compilation as a threat to DP."~~ Mironov names compiler
  options in 2012. Correct claim: no work has made build configuration an
  experimental variable.
- ~~"First binary-level audit."~~ VERROU, CraftHPC and BMOA are binary-level.
  Correct claim: first binary-level audit of a *privacy* property.
- ~~"The criterion predicts realized ε."~~ Measured false; it predicts proof
  applicability.

## Reproduction

```sh
make reproduce      # every headline number, from clean
make check          # dp-fp-check against this repo's own build and parameters
make matrix         # emitted FP ops per (arch, -O level)
make llvmcheck      # the dp-bound LLVM pass (needs clang + LLVM development files; skips without them)
make laplace        # the second mechanism (add diffprivlib to include the real library)
make support        # the exact support condition against the oracle
```

Requires GCC or Clang, MPFR, and Python ≥ 3.13 (`math.fma`). 347 C assertions and
253 Python tests (20 skipped where an optional tool is absent). `make reproduce` from a clean clone passed on
Windows/MSYS2 on 2026-10-15. Every measurement in this report is regenerated by that target;
none of the numbers are transcribed by hand.

## Open

| item | why |
|---|---|
| x87 excess precision | needs a 32-bit toolchain; Docker per `PLAN.md` |
| reassociation | `-ffast-math` is inert on this mechanism — needs one containing a summation |
| smartnoise-core harness | Rust; η gap quantified from source, not yet run |
| Covington/PSI `struct.pack` repack | unexamined |
| unmodelled shift/scale ops | measured for diffprivlib (docs/40); the LLVM pass counts 4 + 3 roundings in its C port. smartnoise and Covington pending |
| disclosure | drafted, not sent — the maintainer's call |
