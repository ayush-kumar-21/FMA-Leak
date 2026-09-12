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

---

## F4 — Contraction is arch-gated, and Clang contracts too (from CI, day 0)

The CI matrix (`.github/workflows/verify.yml`, run 34694156348) compiled the
same source on x86-64 and recorded the emitted FP operations:

| compiler | `-march` | default | `-ffp-contract=off` | contracted? |
|---|---|---|---|---|
| gcc | baseline | `mulsd mulsd addsd mulsd` | `mulsd mulsd addsd mulsd` | **no** |
| clang | baseline | `mulsd mulsd addsd mulsd` | `mulsd mulsd addsd mulsd` | **no** |
| gcc | `x86-64-v3` | `vmulsd `**`vfmadd132sd`**` vmulsd` | `vmulsd vmulsd vaddsd vmulsd` | **yes** |
| clang | `x86-64-v3` | `vmulsd `**`vfmadd213sd`**` vmulsd` | `vmulsd vmulsd vaddsd vmulsd` | **yes** |

Two corrections to the proposal's fact table (§3.1), both material.

### F1 is wrong about Clang

The proposal states: *"Clang and MSVC default to off because contraction is
value-changing under IEEE 754; GCC and AppleClang contract by default."*

**Clang contracts by default.** Its default is `-ffp-contract=on` — not `off` —
which permits contraction within a statement, matching the C standard's default
`FP_CONTRACT ON`. Clang changed this in version 14. Measured above: at
`-march=x86-64-v3` Clang emits `vfmadd213sd` with no flag requested.

The GCC-vs-Clang framing the proposal leans on does not survive measurement.
GCC's `fast` differs from Clang's `on` in *scope* (across statements vs within
one), not in whether contraction happens at all.

### The hazard is gated on the hardware baseline, not just the compiler

On **baseline x86-64 there is no contraction at all**, from either compiler,
because the baseline ISA has no FMA unit. `-ffp-contract=off` changes nothing
there — the flag is a no-op.

So the proposal's consequence for F1 — *"A DP library built normally with GCC is
already affected"* — is **false for the most common build target**. Distribution
packages compiled for baseline x86-64 emit no FMA. The hazard requires:

- `-march=` at x86-64-v3 or above (Haswell+), or `-mfma`, **or**
- an architecture where FMA is baseline — notably **arm64**, which is why it
  reproduced immediately on the Apple M4 Pro development machine.

This narrows the scope claim considerably and should be stated up front rather
than discovered by a reviewer. It also explains why this went unnoticed: the
default build on the most-deployed target does not exhibit it.

Combined with `docs/12-refutation-and-pivot.md` (contraction is safe anyway),
the practical exposure from FMA specifically is now: **arm64 or `-march=v3`+
builds, of a C/C++ snapping implementation that does not exist, and it would be
sound even if it did.** The value of the FMA result is entirely as the worked
example that establishes the signed-error criterion.
