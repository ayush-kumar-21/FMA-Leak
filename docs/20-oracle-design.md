# The Exact Realized-ε Oracle — Design

Design for Phase 2, the novel core. Written before implementation;
`docs/21-oracle.md` will record what the built thing actually does and measures.

## What it computes

Given a **compiled binary** of the snapping mechanism and a neighbouring dataset
pair, output the exact realized ε and the exact atom boundaries that produced it.
No sampling, no confidence intervals, no floating-point in the measurement path.

```
oracle(libsnap, f_D, f_D', B, λ, Λ)  ->  ε_realized : exact
                                         atoms      : [(o, p_D(o), p_D'(o))]
```

## Why exact is forced, not preferred

Day 0 settled this. The privacy-relevant event — a contraction-perturbed pre-snap
value crossing a snapping boundary — has probability ~10⁻¹⁶ per draw. F3 measured
473,223 perturbed intermediates producing **0** changed outputs; F5 aimed 20,434
probes directly at the boundary and still got **0**. Every empirical method in the
DP auditing literature is structurally incapable of reaching this event.

The oracle does not sample the event. It **decides** it.

## Structural basis — and it is the proof's own

`pre(U*) = clamp_B(f(D)) ⊕ S ⊗ λ ⊗ LN(U*)` is monotone in `U*` for fixed `S`, so
the preimage of each output atom is a **contiguous interval** of `U*`. Enumerate
**atom boundaries**, not the ~2⁶² input space:

| quantity | size |
|---|---|
| grid atoms | `2·floor(B/Λ) + 1` (13 at B=100, Λ=16) |
| clamp atoms | 2, at exactly `−B` and `+B` |
| bisection steps per boundary | ~62 over the double ordering |
| evaluations per (dataset, sign) | ~900 |
| total for one ε | ~3,600 calls |

The cost is independent of how rare the event is. That is the whole point.

**Correction, from Phase 1.** An earlier draft of this document gave the atom
count as `2B/Λ + 1`, which silently assumes `Λ | B`. Mironov requires only
`λ < B < 2⁴⁶λ`, never divisibility, and at the project's standing parameters
`B/Λ = 100/16 = 6.25` — the formula does not even return an integer. The outer
clamp of spec step #8 emits exactly `±B`, so those are two further atoms sitting
off the grid, and the support is `(multiples of Λ) ∪ {−B, +B}`. A Phase 1 unit test
asserted the pure-grid property and failed, which is how this surfaced; see
`docs/11-ledger.md`. The clamped-tail handling below already covers these atoms —
only the count was wrong.

## The probability identity — atom mass is a subtraction

Mironov draws `U*` with exponent ~ Geom(½) and significand ~ U{0,1}⁵², i.e. each
double proportional to its ulp. So `Pr[u] = ulp(u) = next(u) − u`, and over a
contiguous run of doubles that **telescopes**:

```
Pr[U* ∈ [a, b)]  =  Σ ulp(u)  =  b − a          exactly, for representable a, b
```

Verified over 1.2M consecutive doubles from six starting points, spanning multiple
binade boundaries: discrepancy exactly 0.

This is the load-bearing simplification. There is no per-binade summation and no
accumulated error, because there is no accumulation — an atom's mass is the exact
rational difference of its two boundary doubles. `Fraction(float)` is exact, so the
entire measurement path is integer arithmetic.

Caveat for the ledger: the geometric exponent is truncated in every real
implementation (Covington at 1023 steps), so the realized draw carries mass
`1 − 2⁻¹⁰²³` rather than 1. The oracle reports that defect rather than hiding it.

## Architecture — three units, one direction of dependency

```
src/snapping.c ──compiled per config──▶ libsnap.{so,dll}
                                              │  ctypes
                                              ▼
                                   tools/oracle/probe.py     evaluates the BINARY
                                              │
                                              ▼
                                   tools/oracle/search.py    monotone bisection
                                              │
                                              ▼
                                   tools/oracle/measure.py   exact rationals, ε
```

| unit | does | depends on |
|---|---|---|
| `probe.py` | loads a build, calls `snap_pre(f,B,λ,S,U)`, checks monotonicity | ctypes, the shared lib |
| `search.py` | bisects the double ordering for each atom boundary | `probe` |
| `measure.py` | atom mass `b−a`, ratios, ε, hole test | `fractions` only |

`measure.py` never imports `probe`. It takes boundaries in and returns rationals
out, so it is unit-testable against brute force with no compiler involved.

## Why FFI into the compiled artifact, and not a model

| approach | verdict |
|---|---|
| **FFI into the compiled shared library** | **chosen** |
| reimplement the arithmetic in Python | rejected — the model drifts from the binary, which is the exact defect this project reports in smartnoise-core |
| do everything in C with GMP | rejected — see below |

The C option fails on a point that is decisive here: **the oracle's own arithmetic
would be compiled by the compiler under test**, and could itself be contracted,
reassociated, or evaluated at excess precision. An oracle subject to the
transformations it audits cannot be trusted about them.

Python's `Fraction` is unbounded-integer arithmetic. It cannot be perturbed by any
flag on the mechanism's build. Only the mechanism is compiled; the measurement is
not. That asymmetry is a correctness requirement, not an implementation
convenience.

## Monotonicity — assumed, then checked

Bisection is valid only if `U* ↦ pre` is monotone. It should be: a correctly
rounded `LN` is monotone non-decreasing, multiplication by a constant is monotone,
addition of a constant is monotone, and rounding preserves weak monotonicity.

`probe.py` asserts it per build rather than trusting it. **A break is a finding,
not a bug** — it would mean a transformation destroyed the structure Mironov's
proof relies on, which is a stronger result than anything the criterion predicts.
Fallback per `PLAN.md`: segment-wise exhaustive enumeration on reduced params.

Two structural exceptions, handled as separate monotone segments:

- **Clamped tails.** Beyond `±B` the output is constant, so the preimage is a
  half-infinite run of doubles rather than an interval bisection can find.
- **`S = −1` tie asymmetry.** Ties resolve toward +∞, so for `S = −1` the preimage
  is half-open `(l, r]` rather than `[l, r)`. `docs/10-spec.md` records the extra
  `(1+2η)` factor this costs the proof.

## ε, and the hole test

```
p_D(o)  =  ½·(mass of S=+1 preimage)  +  ½·(mass of S=−1 preimage)     exact
ε       =  max_o | ln( p_D(o) / p_D'(o) ) |
```

The ratio is an exact rational. Only `ln` is irrational, and it is applied **once,
at the end, to an exact input** — bounded to arbitrary precision rather than
accumulated. Report the rational ratio alongside ε so the number stays auditable.

**Hole test.** Any atom with `p_D(o) > 0` and `p_D'(o) = 0` gives ε = ∞: a support
mismatch, the catastrophic failure mode floating-point DP mechanisms exist to
prevent. Decided exactly for every atom on every configuration. No sampling method
can establish a zero.

## Validation before it is believed

1. **Brute force.** Small `B`, small `λ`, full enumeration of the reachable `U*`
   set; the oracle must agree exactly. This is the acceptance test.
2. **Theorem 1 agreement.** On the reference build, `ε_realized ≤ ε_claimed` must
   hold. The oracle disagreeing with Mironov where Mironov applies means the
   oracle is wrong.
3. **Round-trip.** Atom boundaries must partition the input space with masses
   summing to the truncated total, exactly.
4. **Contraction invariance.** Phase 3's first prediction: contraction moves atom
   boundaries but must leave ε unchanged. Measured, not argued.

## What this buys Phase 3

The criterion predicts signs; the oracle measures magnitudes. Each transformation
becomes one row:

| transformation | criterion predicts | oracle measures |
|---|---|---|
| FMA contraction | safe (removes a rounding) | ε unchanged, boundaries moved |
| double rounding (MPFR→f64) | **unsafe** | ? |
| non-correctly-rounded libm | **unsafe** | ? |
| x87 excess precision | **unsafe** | ? |
| reassociation / `-ffast-math` | **unsafe** | ? |

Every disagreement is either a criterion bug or a finding. Both are publishable;
neither is a dead end.

## Risks

| risk | response |
|---|---|
| Monotonicity fails under some build | Report as finding; exhaustive enumeration on reduced params |
| Too slow at realistic `B` | Atom count is `2B/Λ+1`, cost linear in it; reduce `B` and report scaling |
| ctypes overhead dominates | Batch the bisection in C, keep the rational accounting in Python |
| `Λ` not a power of two in some impl | Spec assumption #9; assert at setup rather than proceed silently |
