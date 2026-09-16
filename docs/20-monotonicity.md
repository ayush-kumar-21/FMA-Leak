# Monotonicity of `U* ↦ pre-snap`

The oracle bisects. Bisection is valid only if the map from the uniform draw to
the pre-snap value is monotone, so that each output atom's preimage is a
contiguous interval. This document records the argument and the measurement.

**A break would be a finding, not a bug.** It would mean a compiler
transformation destroyed the structure Mironov's proof itself relies on — a
stronger result than anything the signed-error criterion predicts. The fallback
in that case is segment-wise exhaustive enumeration on reduced parameters
(`PLAN.md`, Phase 2 risk row).

## The argument

```
pre(U*) = clamp_B(f(D))  ⊕  (S ⊗ λ) ⊗ LN(U*)
```

with `f(D)`, `B`, `λ` and `S` all fixed. Working outwards:

| step | why it preserves order |
|---|---|
| `LN` | `ln` is strictly increasing, and a **correctly rounded** `LN` is monotone non-decreasing: rounding to nearest cannot invert two already-ordered reals |
| `× (S·λ)` | multiplication by a nonzero constant is monotone — increasing for `S = +1`, decreasing for `S = −1` |
| `+ cf` | adding a constant is monotone |
| each rounding | round-to-nearest is monotone non-decreasing, so it preserves weak order at every step |

So `pre` is weakly monotone in `U*`: increasing for `S = +1`, decreasing for
`S = −1`. Weakly, not strictly — many `U*` share a pre-snap value, which is
exactly why atoms have positive measure.

The correctly-rounded `LN` matters here. A libm that is *not* correctly rounded
carries no monotonicity guarantee, and a single inversion would invalidate the
bisection. This is a second, independent reason assumption #2 is load-bearing —
the first being the proof's own error bound.

## The measurement

`probe.is_monotone` asserts it per build rather than trusting the argument.
Swept over **20,108 values of `U*`** spanning binades 1 through 200, dense within
each binade:

| build | `S = +1` | `S = −1` |
|---|---|---|
| reference (`-O2 -march=x86-64-v3`) | monotone | monotone |
| contracting (`vfmadd132sd`) | monotone | monotone |
| non-contracting (`-ffp-contract=off`) | monotone | monotone |

No break in any configuration.

The check is also non-vacuous in the way that matters: `is_monotone` has its own
unit test feeding it a deliberately inverted sequence, which it must reject. A
precondition check that cannot fail is not a check — the lesson day-0's F3 paid
for.

## Why this is checked per build, not once

Monotonicity is a property of the *compiled artifact*, not of the source. The
argument above assumes each operation rounds to nearest exactly once. A
transformation that breaks that assumption — excess precision spilling
inconsistently, a vectorised reduction reassociating across lanes, a
non-correctly-rounded libm substituted at link time — could in principle invert
two adjacent draws.

Contraction specifically cannot: it *removes* a rounding, and a single
correctly-rounded fused operation is still monotone. That is consistent with the
measurement above and with the criterion's prediction.

Phase 3 runs this same check on the transformations the criterion predicts are
unsafe. If one of them breaks monotonicity, that is the headline, and the oracle
falls back to enumeration for that configuration.
