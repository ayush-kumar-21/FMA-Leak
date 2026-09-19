# The Rounding-Assumption Ledger

One row per arithmetic site in the reference implementation (`src/snapping.c`):
what Mironov's proof assumes, what the source says, what the binary does, and the
**signed** verdict — error-decreasing is safe, error-increasing is not.

This is the criterion applied to our own code first. Phase 4 applies it to
deployed libraries.

Assumption numbers are `docs/10-spec.md`. Every row's "binary" column comes from
emitted assembly, not from reading the source.

## The nine proof-assumed sites

| # | Site | Proof assumes | Source delivers | Binary emits | Verdict |
|---|---|---|---|---|---|
| 1 | draw `U*` | ulp-proportional; every double in (0,1) reachable | `ustar_draw`: exponent = 1 + ctz(fair bits), significand 52 bits, refills on an all-zero word | integer ops only | **exact** |
| 2 | `LN(U*)` | correctly rounded, ONE rounding | `ln_cr`: MPFR + Ziv loop, `mpfr_can_round` before narrowing to double | `call mpfr_log` | **exact** |
| 3 | `S ⊗ λ` | exact (sign-bit flip) | `(double)S * lambda` | `vmulsd` | **exact** — S = ±1 |
| 4 | `λ ⊗ LN(U*)` | ONE correctly-rounded multiply | `sl * ln_cr(U)` | `vmulsd`, or fused into #5 | **safe** |
| 5 | `clamp(f) ⊕ (…)` | ONE correctly-rounded add | `cf + sl * ln_cr(U)` | `vaddsd`, or `vfmadd132sd` | **safe** |
| 6 | inner `clamp_B` | exact, stable | `clamp_b`: two compares, no arithmetic | `vcomisd` / `vminsd` | **exact** |
| 7 | `⌊·⌉_Λ` snap | exact, ties → +∞, preimage `[x−Λ/2, x+Λ/2)` | `snap_round`: divide by power of two, `floor`, exact fractional compare | `vdivsd`, `vroundsd`, `vmulsd` | **exact** |
| 8 | outer `clamp_B` | exact, pure post-processing | `clamp_b` again | `vcomisd` / `vminsd` | **exact** — but see below |
| 9 | `Λ` | smallest power of two ≥ λ | `snap_lambda_for`: `frexp`, with `m == 0.5` detecting an exact power of two | `call frexp`, `ldexp` | **exact** |

Rows 4 and 5 are the only ones a compiler can change, and it changes them
together — by fusing them into one operation.

## What contraction actually does here

`snap_pre` compiled at each configuration, FP ops in the function body:

**GCC 16.2.0**

| arch | `-O0` | `-O1` | `-O2` | `-O3` | `-Ofast` |
|---|---|---|---|---|---|
| baseline x86-64 | `mulsd mulsd addsd` | same | same | same | same |
| `-march=x86-64-v3` | `vmulsd vmulsd vaddsd` | same | `vmulsd `**`vfmadd132sd`** | fused | fused |

**Clang 22.1.8**

| arch | `-O0` | `-O1` | `-O2` | `-O3` | `-Ofast` |
|---|---|---|---|---|---|
| baseline x86-64 | `mulsd mulsd addsd` | same | same | same | same |
| `-march=x86-64-v3` | `vmulsd `**`vfmadd213sd`** | fused | fused | fused | fused |

Four facts, all measured:

1. **Baseline x86-64 never contracts**, at any optimisation level, under either
   compiler — the baseline ISA has no FMA unit, so `-ffp-contract=off` is a no-op
   there.
2. **The two compilers differ on *when*.** GCC contracts only from `-O2`; **Clang
   contracts at `-O0`**. Clang's `-ffp-contract=on` is applied in the frontend
   during IR generation, not as a backend optimisation, so **a debug build is not
   a contraction-free build under Clang.** Anyone reasoning "we reproduce this at
   `-O0`, so contraction is not involved" is wrong on Clang and right on GCC.
3. **The fused multiply is the inexact one.** The surviving `vmulsd` is `S * λ`
   (exact, assumption #3); the fma is `sl * ln(U) + cf`, collapsing #4 and #5.
4. **The two compilers agree on every number.** Built with Clang, the whole
   day-0 suite reproduces bit-identically — F2 `149,836/1,000,000`, F3 `473,223`
   pre-snap with `0` output divergence, F5 `0 / 318 / 318` — and the oracle
   returns `ε_realized = 0.10000000000000146`, the same exact rational GCC gives
   (`docs/21-oracle.md`). Contraction moves **0 of 16** atom boundaries under
   Clang as under GCC, on a guard of 9.14% perturbed intermediates.

That third point is the one that matters and the one day-0's F3 got wrong. Its
`snap.c` fused `S * noise` instead — an exact multiply — so contraction was a
numerical no-op and the experiment could not have detected anything. See
`docs/00-day0-findings.md` F5, which now asserts the distinction in CI.

**Verdict for rows 4 and 5: safe.** Fusing removes a rounding, so the delivered
error is strictly inside the `(1+η)²` envelope Lemma 1 allows. Measured, not
argued: fused was never worse than unfused across 200,000 draws against exact
rational arithmetic, worst relative error `1.110e-16` fused against `2.198e-12`
unfused (`experiments/00_probe/signed_error.py`).

## Sites the proof does not model

PLAN calls for these explicitly. The first is ours; the rest are not.

### The outer clamp can leave the grid

Spec step #8 emits exactly `±B`, and Mironov requires only `λ < B < 2⁴⁶λ` — never
that `B` be a multiple of `Λ`. So the support is

```
support  ⊆  (multiples of Λ)  ∪  {−B, +B}
```

and it collapses to "multiples of Λ" only when `Λ | B`. At the project's standing
parameters `B = 100, Λ = 16` it does not: `B/Λ = 6.25`, and the tails land on
`±100`, off-grid. Found by the Phase 1 unit test that asserted the pure-grid
property and failed.

Consequences: PLAN's `demo()` self-check ("support ⊆ multiples of Λ") is true
only under an unstated divisibility condition, and the oracle's atom count
`2B/Λ + 1` (`docs/20-oracle-design.md`) assumes it too. The oracle's clamped-tail
handling covers the general case; the *count* needs `Λ | B`. Both are now stated
rather than assumed. **Verdict: not a soundness defect** — the two clamp atoms
are well-defined and the proof's post-processing argument still applies — but it
is a counting defect, and the oracle must not inherit it.

### Shift, scale, and their inverses — absent from the proof entirely

Mironov clamps symmetrically about zero. **Every** deployed implementation
pre-shifts by the interval midpoint and divides by the sensitivity, then undoes
both afterwards. Those are floating-point operations the proof does not model at
all, so no assumption bounds their error.

The reference implementation deliberately does **not** do this — it implements
the spec as written, sensitivity 1 and symmetric bounds, so that the ledger above
has no unmodelled rows. Phase 4 audits the shift/scale arithmetic in
smartnoise-core, Covington/PSI and diffprivlib, where it is present.

### The geometric exponent is truncated in practice

The spec's draw has an unbounded geometric exponent. `ustar_draw` caps at
`k = 1074`, below which every double is zero; Covington caps at 1023 steps. Both
truncate a tail of mass `< 2⁻¹⁰²³`, far under the `η = 2⁻⁵³` the proof already
tolerates. **Verdict: safe**, and recorded rather than hidden — the oracle carries
the truncated total rather than normalising it away.

## How this ledger is kept honest

`make test` asserts every row's source-side claim (335 checks), and the CI job
`reference-implementation` gates it. Assumption #2 is checked against vectors
generated by CPython's `decimal` — libmpdec, not MPFR — so the correctly-rounded
log is not validated against the library that implements it.

The binary column is regenerated from assembly, not maintained by hand. When it
disagrees with the source column, that disagreement is the finding.
