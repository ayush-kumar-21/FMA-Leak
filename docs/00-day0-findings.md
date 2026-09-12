# Day 0 — Premise Verification

Run before committing to the plan. Everything below is reproduced by
`experiments/00_probe/`. Machine: Apple M4 Pro (arm64, native FMA),
GCC 16.2.0 (Homebrew), macOS Darwin 25.6.

## F1 — CONFIRMED. GCC contracts the snapping mechanism at plain `-O2`.

No `-ffast-math`, no unsafe flag, no misconfiguration:

```
gcc-16 -O2 -S snap.c               ->   fmul  ...  fmadd  ...
gcc-16 -O2 -ffp-contract=off -S    ->   fmul  ...  fmul   fadd  ...
```

The multiply-add `clamp(f(D)) + S·λ·ln(U)` becomes one `fmadd` — two IEEE
roundings collapsed into one, in the low-order bits the privacy proof reasons
about. The document's central factual claim holds on this toolchain.

## F2 — CONFIRMED, and larger than expected. Contraction perturbs 15% of draws.

Isolating the pre-snap arithmetic `cf + sl·ln(U)` and comparing the two builds
over 1,000,000 uniform draws:

| | |
|---|---|
| pre-snap values compared | 1,000,000 |
| values differing between builds | **150,159 (15.02%)** |
| magnitude of each difference | 1 ulp |

The arithmetic the proof reasons about is demonstrably not the arithmetic that
executes. This is the strongest form of the document's premise.

## F3 — THE PROBLEM. The document's proposed experiment cannot detect this.

The document proposes (§3.2): *"Sample both binaries at scale, holding the
random stream fixed, and record the exact set of representable outputs."*

We ran exactly that. Result:

| | |
|---|---|
| snapped outputs compared (2 datasets × 2M draws) | 4,000,000 |
| outputs differing between builds | **0** |
| distinct outputs in support, either build | 16 (identical sets) |
| boundary-targeted adversarial probes | 20,434 |
| divergent probes | **0** |

**Sampling returns a null result, and the null result is wrong.** Not because
the mechanism is robust — because the event is unreachable by sampling.

### Why

Snapping rounds to a multiple of Λ (here Λ=16). A 1-ulp perturbation of a value
of magnitude ~10 is ~1.8×10⁻¹⁵. The snapped output changes only when the
pre-snap value lands within 1 ulp of a snapping boundary:

```
P(output differs)  ≈  1 ulp / Λ  ≈  1.8e-15 / 16  ≈  1e-16 per draw
```

At 10⁶ draws/second, the expected time to observe one divergence by random
sampling is on the order of **3 million years**. No sampling budget reaches it.
Our boundary-targeted probe also missed, because it targeted the *mathematical*
snapping boundary rather than the *floating-point preimage* of that boundary
under each specific build.

## The consequence for the project

The three findings together say something sharper than the original proposal:

> The perturbation is real and pervasive (15% of draws), the privacy-relevant
> event is real but has probability ~10⁻¹⁶, and therefore **every empirical
> method in the DP auditing literature — statistical, grey-box, sampling-based —
> is structurally incapable of detecting it.**

This is why the project needs an **exact** method rather than a sampling method,
and that requirement is what carries the novelty. See `PLAN.md` Phase 2.

A sampling-based version of this project would have produced "no effect found"
in week 3 and stopped. That would have been a false negative published as a
safety result.

## Secondary finding — contraction sensitivity depends on expression shape

The sign multiply `S · noise` with `S = ±1` is **exact** in floating point, so
fusing it is numerically a no-op. The scale multiply `λ · ln(U)` is **inexact**,
so fusing it is not. Whether a given implementation is affected therefore
depends on which multiply GCC chooses to fuse — a source-level association
detail invisible at the algorithm level, and not mentioned in any DP
implementation guidance.

Three source spellings of the same mathematical mechanism were tested; all three
emitted `fmadd`, but establishing *which* multiply was fused required isolating
the arithmetic. This becomes Phase 1's "contraction-sensitivity map".
