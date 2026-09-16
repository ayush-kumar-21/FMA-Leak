# The Exact Realized-ε Oracle — Results

What the built oracle does and what it measures. Design and its rationale:
`docs/20-oracle-design.md`. Monotonicity, the bisection's precondition:
`docs/20-monotonicity.md`.

```sh
make libpair        # the mechanism, contracting and not
make oracle         # 45 tests across measure / probe / search / oracle
```

## What it computes

Given a **compiled shared library** and a neighbouring dataset pair, the exact ε
that binary realizes — no sampling, no confidence intervals, no floating-point
anywhere in the measurement path.

At `B = 100`, `λ = 10`, `Λ = 16`, `f(D) = 1`, `f(D′) = 2`:

| | |
|---|---|
| atoms | **15** — 13 on the grid (`−96 … 96`), plus 2 at the clamp (`±100`) |
| holes | **none** |
| max likelihood ratio | exact rational, 330-digit numerator and denominator |
| | `= 1.1051709180756493` |
| **ε_realized** | **0.10000000000000146** |
| ε_claimed (`1/λ + 12Bη/λ + 2η`) | `0.10000000000001355` |
| `ε_realized ≤ ε_claimed` | **yes**, headroom `1.208e-14` |

The atom count is the Phase 1 divisibility finding showing up as arithmetic:
`2·floor(B/Λ) + 1 = 13` grid atoms plus the two clamp atoms, because `Λ ∤ B`
(`100/16 = 6.25`). The naive `2B/Λ + 1` does not even return an integer here.

The realized ε exceeds the ideal `1/λ = 0.1` by `1.46e-15`. The proof budgets
`1.355e-14` for floating-point effects, so the mechanism consumes about **11% of
its own error budget** — measured exactly, not bounded.

## The headline: contraction does not move a single atom boundary

The criterion predicts FMA contraction is safe because it removes a rounding.
The oracle now measures that, rather than arguing it.

Same source, two builds, differing only in `-ffp-contract`:

```
contract on : vmulsd  vfmadd132sd
contract off: vmulsd  vmulsd  vaddsd
```

| | contracting | non-contracting |
|---|---|---|
| atoms | 15 | 15 |
| ε_realized | `0.10000000000000146` | `0.10000000000000146` |
| max ratio | identical **exact rational** | identical **exact rational** |
| atom probabilities | identical, all 15 | identical, all 15 |
| **atom boundaries moved** | **0 / 16** | — |

### Why this is not another vacuous null

Day 0's F3 reported "0 divergences over 4,000,000 samples" from an experiment
that could not have produced anything else. The same trap is available here, so
the invariance result is gated on a guard that must fire first:

| | |
|---|---|
| `snap_pre` values differing between builds | **38,052 / 400,000 (9.51%)** |
| perturbed values within ±64 ulps of an atom boundary | **38** |
| atom boundaries that moved | **0** |

The first guard nearly failed for an instructive reason. An initial sweep walked
200,000 consecutive doubles upward from `U = 0.5` and found **zero** divergence,
which would have made the whole comparison vacuous. Divergence is not uniform in
`U*`: it concentrates where `cf + sl·ln(U) ≈ 0` and cancellation amplifies the
product's rounding error, i.e. near `U ≈ e^(−cf/sl) ≈ 0.905`. Sampling one slice
of the draw measures almost nothing. That is now the sampling strategy in the
regression test, and the guard is a test in its own right.

So: contraction perturbs about one draw in ten, perturbs values immediately
adjacent to atom boundaries, and still moves no boundary at all. ε is unchanged
**bit for bit**, not merely within tolerance.

This is what the exact method buys. Sampling can report "no divergence observed."
The oracle reports that the boundary doubles themselves are identical — a
statement about all `2^62` draws, established by examining 16 of them.

## How it is validated

Four gates, all green (`docs/20-oracle-design.md`):

1. **Brute force.** On a reduced range, bisection agrees exactly with
   enumerating every reachable double one at a time and summing ulps.
2. **Theorem 1.** `ε_realized ≤ ε_claimed` on the reference build. An oracle
   that contradicts Mironov where Mironov applies is broken, not interesting.
3. **Round trip.** Atom masses sum to `interval_mass(2⁻¹⁰⁷⁴, 1)` exactly — every
   atom accounted for, with the truncation reported rather than normalised away.
4. **Contraction invariance.** Above, with its non-vacuity guard.

## Structure

| unit | does | depends on |
|---|---|---|
| `probe.py` | loads a build, calls `snap_pre`, checks monotonicity | ctypes, the shared library |
| `search.py` | bisects the double ordering for atom boundaries | `probe` |
| `measure.py` | atom mass `b − a`, ratios, ε, hole test | `fractions` only |
| `oracle.py` | composes the above into `realized_epsilon` | all three |

`measure.py` never imports `probe`, so the rational accounting is unit-tested
with no compiler involved. That separation is not tidiness — an oracle whose own
arithmetic could be contracted, reassociated, or evaluated at excess precision
cannot be trusted about those transformations. Every number it reports is an
unbounded-integer `Fraction`; no flag on the mechanism's build can perturb one.

## Cost

~62 bisection steps per boundary, 16 boundaries, two datasets: **~2,000 calls**
into the library for a complete exact ε. The full oracle suite runs in **1.1
seconds**. Cost is independent of how rare the privacy-relevant event is, which
is the whole reason this approach works where sampling cannot.
