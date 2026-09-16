# The Original Hypothesis Is Refuted — and What Replaces It

Day 0. Recording this before any code is written against the old thesis.

## What was refuted

The proposal's core claim (§4, "CORE NOVELTY STATEMENT"):

> "A compiler optimization enabled by default breaks the privacy proof of the
> mechanism the DP community adopted specifically to fix floating-point
> vulnerabilities."

**This is false, and the reason is structural rather than incidental.**

Mironov's Lemma 1 is the *only* place Theorem 1 invokes floating-point
behaviour. It bounds each of three operations by an **upper** bound on relative
error, `(1+η)`, and composes them:

```
λ ⊗ LN(u)        ≥ λ·ln(u)(1+η)²
f(D) ⊕ λ⊗LN(u)   ≥ (f(D) + λ·ln(u)(1+η)²)/(1+η)
```

An FMA removes one rounding. Fewer roundings means *less* error, which lands
**strictly inside** the envelope the lemma allows. A proof bounded by
`error ≤ X` is not broken by delivering `error < X`.

### Measured, not argued

Comparing fused vs. unfused against exact rational arithmetic, 200,000 draws:

| | |
|---|---|
| fused strictly closer to the exact value | 29,933 (14.97%) |
| unfused strictly closer | **0 (0.00%)** |
| identical | 170,067 (85.03%) |
| worst relative error, fused | 1.110e-16 |
| worst relative error, unfused | 2.198e-12 |

FMA is **never worse**. The 14.97% here matches the 15.02% divergence rate
measured independently in `docs/00-day0-findings.md` — the two measurements
cross-validate.

**Conclusion: contraction changes the output distribution bit-for-bit but
cannot violate Theorem 1's bound.** Any project whose headline is
"GCC breaks snapping" would have spent six weeks arriving at this.

## Two further scope problems with the original framing

1. **No C/C++ snapping implementation exists.** Google's DP library does *not*
   implement snapping (it uses granularity/discrete-geometric noise);
   smartnoise-core is Rust; PSI/Covington and diffprivlib are Python. Rust does
   not contract. So the proposal's §4.3 criterion "affects deployed systems"
   **fails as written** — there is no deployed C/C++ target to affect.

2. **The method is six weeks old.** BMOA (arXiv:2607.27270, NSAD 2026) already
   does binary-level, paired-ablation attribution of numerical deviations to
   FMA contraction / reassociation / vectorization. Differential compilation
   plus assembly inspection is not a novel apparatus.

Independent prior-art audit scored the original framing **6.5/10**.

---

## The finding that survives — and it is sharper

The refutation is not a dead end. It contains the actual contribution:

> **Differential privacy needs a *signed* error criterion, and every existing
> floating-point analysis tool is unsigned.**

Accuracy and reproducibility tooling — BMOA, FLiT, Verificarlo, Varity, PLINER,
VERROU — measures `|error|`. Deviation is deviation; BMOA's outcome axis is
literally *improving / degrading / neutral*, and improving is still flagged as
a deviation.

But a DP proof of the form `error ≤ bound` is **asymmetric**:

| transformation effect | accuracy tooling | DP soundness |
|---|---|---|
| decreases per-operation error | "deviation" | **SAFE** |
| increases per-operation error | "deviation" | **UNSAFE** |

So:

> **Soundness criterion (this project's central claim).** A floating-point
> program transformation preserves an ε-DP proof of Mironov's form **iff it does
> not increase the per-operation rounding error of any step the proof bounds.**

This single criterion:

- **explains** why FMA contraction is safe (removes a rounding) — our measured result;
- **predicts** which transformations are *not* safe: double rounding, x87 excess
  precision, reassociation, vectorized reductions, non-correctly-rounded libm;
- is **checkable** per site, mechanically;
- is **absent** from both literatures. Privacy researchers never ask what the
  toolchain delivers; numerics researchers never sign the error.

FMA-safety stops being a failed hypothesis and becomes the worked example that
establishes the criterion. That is a stronger position than the original, because
it is *proved* rather than hoped for.

## Where it bites — real defects in shipping code

The criterion immediately flags violations in deployed DP libraries. Both
verified against actual source; neither is reported in any issue tracker.

**1. smartnoise-core — claimed precision is not delivered precision.**

```rust
// validator-rust/src/components/snapping_mechanism.rs
pub fn compute_precision(epsilon: f64) -> Result<u32> {
    Ok(118.max(get_smallest_greater_or_eq_power_of_two(epsilon)? + 2) as u32)
}
pub fn redefine_epsilon(epsilon: f64, b: f64, precision: u32) -> f64 {
    let eta = (-(precision as f64)).exp2();          // eta = 2^-118
    (epsilon - 2.0 * eta) / (1.0 + 12.0 * b * eta)
}
```
```rust
// runtime-rust/src/utilities/noise.rs:706
value += (to_rug!(sign * lambda) * u_star_sample.ln()).to_f64();
//    ^^ plain f64 add: eta = 2^-53        ^^ MPFR(118) THEN f64: double rounding
```

The reported ε is computed with η = 2⁻¹¹⁸ while the arithmetic that executes
delivers η = 2⁻⁵³. The `12·B·η/λ` correction term is understated by 2⁶⁵.
Absolute impact is small at modest B but grows with B: at the theorem's own
limit `B < 2⁴⁶λ`, the true term reaches `12·2⁴⁶·2⁻⁵³ = 0.09375`, reported as ~0.

**Quantified in Phase 3** (`docs/30-criterion-validation.md`): that term is
**additive** and λ cancels out of it, so calling it "a ~9% understatement" is
right only at `ε = 1`. At `ε = 0.1` the same 0.09375 is a **93.75%**
overstatement — the provable ε is 0.19375 against 0.1 reported. Below
`B/λ ≈ 10⁹` the gap is under 1e-9 and irrelevant. Separately, `.to_f64()` after a 118-bit
MPFR rounding is a **double rounding**, structurally violating the
"ONE correctly-rounded multiply" assumption (spec step #4).

**2. diffprivlib — silent degradation of the correctly-rounded log.**

```python
try:
    from crlibm import log_rn
except ModuleNotFoundError:
    log_rn = np.log          # NOT correctly rounded
```

Proof step #2 requires a correctly-rounded `LN`. Without `crlibm` installed the
mechanism silently uses `np.log` and the error is no longer bounded by `(1+η)`.
The docstring acknowledges crlibm is needed "for the most faithful
implementation" — and degrades anyway, with no warning, at import time.

Both are **unsafe-direction** violations, unlike FMA. That asymmetry is the
criterion doing useful work on its first outing.

## Revised contribution

1. **Criterion** — the signed-error soundness condition for FP transformations
   under DP. New; explains and predicts.
2. **Method** — an exact, post-compilation oracle computing a mechanism's
   *realized* ε from the arithmetic that actually executes, via monotone
   boundary search (exact rationals, no sampling). No DP audit is binary-level
   or exact-atom; no FP tool signs the error.
3. **Results** — FMA contraction proved safe (decisive negative); deployed
   violations found in smartnoise-core and diffprivlib; a reference C
   implementation of snapping, which does not currently exist.
4. **Tool** — a checker that flags unsafe-direction transformations in a marked
   privacy-critical region.

## Claims we will not make

Per the prior-art audit, these are not defensible and are struck:

- ~~"No one has studied compilation as a threat to DP."~~ Mironov §1 names
  compiler options and CPU flags in 2012. Correct claim: *no work has made build
  configuration an experimental variable* — verified across the four FP-attack
  papers and a 179-paper auditing corpus.
- ~~"GCC breaks the snapping mechanism's proof."~~ Refuted above, by us.
- ~~"First binary-level audit."~~ VERROU, CraftHPC, BMOA are binary-level.
  Correct claim: first binary-level audit of a *privacy* property.
- ~~"Snapping is deployed in Google's DP library."~~ It is not.
