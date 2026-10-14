# Proposal Revision — §3.2 and §4

The proposal's §3.2 (the demonstration) and §4 (novelty) were written before any
measurement. Both need rewriting, because the central claim was tested on day 0
and is false. This document supplies the replacements and the related-work
positioning.

**The proposal anticipated this.** §4.5 declared both outcomes in advance:

> "If the mechanism proves robust — for instance because clamping absorbs the
> perturbed bits before snapping — the project delivers the first evidence that
> the privacy trusted computing base can safely exclude the compiler, which today
> is an untested assumption rather than a demonstrated fact."

That is the branch that occurred, almost exactly as described. The pivot below is
the pre-declared second outcome being taken, not a retreat from a failed result.

---

## Corrections to §3.1's fact table

Two of the three "established facts" do not survive measurement.

| as written | measured |
|---|---|
| **F1.** "Clang and MSVC default to off because contraction is value-changing under IEEE 754; GCC and AppleClang contract by default." | **Clang contracts by default**, and has since v14 — its default is `-ffp-contract=on`, matching the C standard's `FP_CONTRACT ON`. Measured in CI: at `-march=x86-64-v3` Clang emits `vfmadd213sd` with no flag requested. GCC's `fast` differs from Clang's `on` in *scope* (across statements vs within one), not in whether contraction happens. |
| **F1 consequence.** "A DP library built normally with GCC is already affected." | **False for the most common build target.** Baseline x86-64 has no FMA unit, so nothing contracts at any optimisation level and `-ffp-contract=off` is a no-op there. The hazard needs `-march=x86-64-v3`+ (Haswell), `-mfma`, or an architecture where FMA is baseline — notably arm64. |
| **F2.** contraction breaks compensated arithmetic | stands |
| **F3.** Mironov names compiler options as uncontrolled | stands |

A third correction, from §2.2 and §4.3: **Google's DP library does not implement
snapping.** It uses granularity-based / discrete-geometric noise. The claim
"snapping is deployed in SmartNoise, Google DP and PSI" is wrong in one of three.

Refinement to the contraction condition, from `make matrix`:

| arch | `-O0` | `-O1` | `-O2` | `-O3` | `-Ofast` |
|---|---|---|---|---|---|
| baseline x86-64 | no | no | no | no | no |
| `-march=x86-64-v3` | no | no | **yes** | **yes** | **yes** |

Contraction requires `-O2` or above **and** an FMA unit.

---

## §3.2 — replacement

### As written

> Sample both binaries at scale, holding the random stream fixed, and record the
> exact set of representable outputs each produces. […] A single reproducible
> instance where the compiled mechanism's output distribution violates the
> property its proof guarantees is sufficient.

### Why it cannot work

We ran exactly this. Over 4,000,000 draws across two datasets, **zero** outputs
differed between a contracting and a non-contracting build — and the null is not
evidence of robustness. Snapping rounds to a multiple of `Λ`; a 1-ulp
perturbation changes the output only if the pre-snap value lies within 1 ulp of a
snapping boundary:

```
P(output differs)  ≈  1 ulp / Λ  ≈  1e-16 per draw
```

At 10⁶ draws/second the expected time to observe one divergence is on the order
of **3 million years**. The proposal's decisive experiment is structurally
incapable of producing its own success condition.

Worse, as first written the experiment was **vacuous**: the source fused
`S * noise` with `S = ±1`, which is exact in floating point, so the two binaries
were bit-identical and would have reported 0 even had the mechanism been
maximally fragile. Corrected, it perturbs 9.51% of intermediates and still
reports 0 changed outputs — which is now a measurement rather than an artefact.

### Replacement §3.2 — an exact oracle

Compute the mechanism's **realized ε** exactly, from the compiled binary, with
no sampling.

The construction rests on the proof's own structure: the preimage of each output
atom is a *contiguous interval* of `U*`. So enumerate atom **boundaries** (~62
bisection steps each) rather than the ~2⁶² input space. Under the
ulp-proportional draw `Pr[u] = ulp(u)`, which telescopes, an atom's probability
is the exact rational difference of its two boundary doubles — no summation, no
accumulation, no error term.

1. Build the mechanism as a shared library under the configuration to be tested.
2. Bisect the double ordering for every atom boundary, calling the **binary**
   through FFI. The measurement code is never compiled, so it cannot be
   perturbed by the transformations under audit.
3. Emit atom probabilities as exact rationals; compute
   `ε = max_o |ln(p_D(o)/p_D′(o))|` with the ratio exact.
4. Run the **hole test** on every atom: `p_D(o) > 0` with `p_D′(o) = 0` means
   ε = ∞, decided rather than sampled.

Cost: ~2,000 library calls for a complete exact ε, independent of how rare the
privacy-relevant event is. That independence is the whole point.

---

## §4 — replacement

### The core novelty statement, as written

> "We demonstrate that a compiler optimization enabled by default breaks the
> privacy proof of the mechanism the DP community adopted specifically to fix
> floating-point vulnerabilities."

**Refuted, by us, on day 0.** Mironov's Lemma 1 bounds each operation's relative
error *above*, by `(1+η)`. Contraction removes a rounding and so delivers *less*
error — strictly inside the envelope. A proof bounded by `error ≤ X` is not
broken by delivering `error < X`. Measured over 200,000 draws against exact
rational arithmetic, fused was **never** worse than unfused.

### Replacement core novelty statement

> **Differential privacy requires a *signed* error criterion, and every existing
> floating-point analysis tool is unsigned.** Applying that criterion with an
> exact post-compilation oracle shows FMA contraction is provably safe, and
> uncovers a parameter regime — inside Mironov's own stated side conditions — in
> which the snapping mechanism is not ε-DP for **any** finite ε.

### §4.1 novelty claims, corrected

| # | as written | status | replacement |
|---|---|---|---|
| 1 | First demonstrated compiler-induced break of a DP guarantee | **refuted** | First *exact* measurement of a compiled DP mechanism's realized ε |
| 2 | The threat requires no misconfiguration | **narrowed** | True only on FMA-capable targets at `-O2`+; baseline x86-64 is unaffected |
| 3 | Places the compiler in the privacy TCB | **inverted** | Provides the first *evidence* the compiler can be excluded from the TCB — the §4.5 second branch |
| 4 | Binary-level auditing of DP mechanisms | **narrowed** | VERROU, CraftHPC and BMOA are binary-level. Correct claim: first binary-level audit of a *privacy* property |
| 5 | The defence, not the naive implementation, is what breaks | **refuted for compilers, upheld elsewhere** | The defence does break — but at parameters its own theorem permits, not because of a compiler |

### §4.1 replacement claims

1. **The signed-error criterion.** A transformation preserves an ε-DP proof of
   Mironov's form iff it does not *increase* per-operation rounding error.
   Accuracy tooling measures `|error|`; for a proof of the form `error ≤ bound`,
   the sign decides everything. Absent from both literatures.
   **With its limits measured**: the criterion identifies where a *proof's
   assumptions* break, which is not the same as where a *mechanism leaks*. Two
   of its predictions failed against the oracle, and that refinement is part of
   the contribution rather than a caveat on it.
2. **The exact oracle.** Realized ε from a compiled binary, exactly, via monotone
   boundary search over exact rationals. No DP audit is binary-level *and*
   exact-atom.
3. **A support mismatch inside Theorem 1's stated conditions.** `λ < B < 2⁴⁶λ`
   permits `B/λ` up to 7×10¹³, while the noise cannot reach past `744.44·λ`
   (and, corrected in docs/74, the support already breaks at about `372·λ` for datasets near `-B`).
   Beyond that the clamp never binds and the extreme atom shifts with `f(D)`.
   Measured: ~12% of parameter choices in that regime break, and it **reproduces
   in IBM diffprivlib 0.6.6** at ordinary constructor arguments. The distinguishing
   output has probability ~10⁻³²³ — no sampling method could ever have found it.
4. **The first C reference implementation of snapping**, with all nine
   proof-assumed rounding properties asserted in tests.

### §4.5 — the risk statement, resolved

The proposal named two outcomes. The second occurred, and more:

- Contraction perturbs 9.51% of intermediates and moves **0 of 16** atom
  boundaries. ε is identical as an exact rational.
- So the compiler *can* be excluded from the privacy TCB for this mechanism —
  stated as the proposal's own fallback, now measured rather than assumed.
- And the mechanism's real fragility turned out to be in its **parameter space**,
  which no one was looking at.

---

## Related-work positioning

### BMOA (arXiv:2607.27270, NSAD 2026) — method precedent, concede it

BMOA does binary-level, paired-ablation attribution of numerical deviation to
contraction, reassociation and vectorization. Differential compilation plus
assembly inspection is **not** a novel apparatus, and the proposal should not
claim it. Cite BMOA as precedent and claim the two things it does not have:

- **The sign.** BMOA's outcome axis is *improving / degrading / neutral*, and
  improving is still reported as a deviation. For a DP proof, improving is
  **safe**. No accuracy tool signs the error against a proof obligation.
- **Exactness over a measure.** BMOA attributes deviation in computed values.
  The oracle computes a ratio of *probability measures* over the output
  distribution, exactly. Different object.

### Geimer & Maurice (arXiv:2507.06112) — the closest analogue, and distinguish it

Compilers breaking constant-time code is the right precedent for "a compiler
silently destroying a security property", and the proposal is right to cite it.
But the properties have different shapes, and the distinction should lead:

| | constant-time | differential privacy |
|---|---|---|
| property is | a **predicate over execution traces** — a program either is or is not constant-time | a **ratio over output measures** — bounded by ε, not binary |
| violation is | discrete: one secret-dependent branch suffices | quantitative: error must *increase*, and by enough to move the ratio |
| direction | any deviation from the required shape is bad | error-*decreasing* transformations are **safe** |
| detection | inspect the trace | must measure a distribution — hence the oracle |

Constant-time is destroyed by a transformation that introduces a
secret-dependent path. DP is *not* destroyed by a transformation that reduces
error, which is why contraction is safe here and would be alarming there. Saying
"this is Geimer & Maurice for DP" flattens exactly the asymmetry that makes the
criterion necessary.

### Unsigned FP tooling — FLiT, Verificarlo, Varity, PLINER, VERROU

All measure `|error|` for accuracy or reproducibility. Sound, mature, and
structurally unable to answer "does this transformation preserve a proof bounded
above?" because they discard the sign. This is the gap the criterion fills.

### DP auditing — grey-box (arXiv:2602.17454), statistical, black-box

The state of the art operates on source or algorithm state, and is
sampling-based. Day 0 established that the privacy-relevant event here has
probability ~10⁻¹⁶ per draw, and the support-mismatch atom ~10⁻³²³. **Every
sampling-based method in the literature is structurally incapable of reaching
either.** That is not a criticism of those tools; it is the boundary of what
sampling can establish, and it is the argument for an exact method.

### Mironov (CCS 2012)

Names "compiler options, math libraries, and settings of CPU flags" as
uncontrolled variables. The defensible claim is **not** that no one has studied
compilation as a threat to DP — Mironov named it in 2012 — but that **no work has
made build configuration an experimental variable**, verified across the four
FP-attack papers and a 179-paper auditing corpus.
