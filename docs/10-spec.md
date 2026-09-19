# Snapping Mechanism — Exact Specification

Extracted from Mironov, *On Significance of the Least Significant Bits for
Differential Privacy*, ACM CCS 2012, §5.2.
PDF: https://www.microsoft.com/en-us/research/wp-content/uploads/2012/10/lsbs.pdf

## Definition (verbatim, §5.2 p.11)

> f̃(D) ≜ clamp_B(⌊clamp_B(f(D)) ⊕ S ⊗ λ ⊗ LN(U\*)⌉)

where `⊕`/`⊗` are floating-point add/multiply, `U*` is uniform over D∩(0,1)
with each double drawn proportional to its ulp, `S` uniform over {−1,+1},
`LN` a correctly-rounded natural log, `Λ` the smallest power of two ≥ λ, and
`⌊·⌉` rounds to the nearest multiple of Λ **with ties toward +∞**.
Sensitivity of f is assumed 1.

## Privacy theorem

> **Theorem 1.** f̃ satisfies (1/λ + 2⁻⁴⁹·B/λ)-differential privacy when
> λ < B < 2⁴⁶·λ.

The bound the proof actually derives (and which every implementation uses) is
tighter:

```
ε_effective = 1/λ + 12·B·η/λ + 2η        with η = 2⁻⁵³
```

Note: Mironov defines η as the **largest** value with 1⊕η = 1 — half the usual
C `DBL_EPSILON`. Inverted for implementations (users specify ε, not λ):

```
ε′ = (ε − 2η) / (1 + 12·B·η)      λ = 1/ε′      requires ε > 2η
```

Side conditions used inside the proof: `Bη/λ < 2⁻⁷` and `1 ≤ Λ/λ < 2`.

The first of those is not an extra requirement. With `η = 2⁻⁵³`,
`Bη/λ < 2⁻⁷` rearranges to `B < λ·2⁴⁶` — algebraically **the same bound** as
Theorem 1's stated range. Listed separately above because Mironov states them
separately; `snap_check_params` keeps a flag for each and the Phase 1 unit
tests assert the equivalence over a 60-octave sweep rather than leave it to
the reader.

## The nine proof-assumed rounding properties  ← the core of this project

Lemma 1 carries the decisive sentence:

> "This is the only place in the proof of the main theorem where we use the
> facts that **⊕, ⊗, and LN(·) are all implemented with exact rounding**."

| # | Step | Assumption |
|---|---|---|
| 1 | draw `U*` over D∩(0,1) | exactly ulp-proportional; every double in (0,1) reachable |
| 2 | `LN(U*)` | **correctly rounded** log, ONE rounding, rel. error ≤ 1+η |
| 3 | `S ⊗ λ` | **exact** (sign-bit flip), contributes no error |
| 4 | `λ ⊗ LN(U*)` | **ONE** correctly-rounded multiply, rel. error ≤ 1+η |
| 5 | `clamp(f(D)) ⊕ (…)` | **ONE** correctly-rounded add, rel. error ≤ 1+η |
| 6 | inner `clamp_B` | **exact**, and stable: \|x−y\|≤1 ⟹ \|clamp x − clamp y\|≤1 |
| 7 | `⌊·⌉_Λ` snap | **exact** via bit manipulation; ties → +∞; preimage of each output is exactly [x−Λ/2, x+Λ/2) |
| 8 | outer `clamp_B` | **exact**; pure post-processing |
| 9 | `Λ` | exactly the smallest power of two ≥ λ |

The proof's error chain, steps 4 and 5 rounded **separately**:

```
LN(u)               ≥ ln(u)(1+η)
λ ⊗ LN(u)           ≥ λ·ln(u)(1+η)²
f(D) ⊕ λ⊗LN(u)      ≥ (f(D) + λ·ln(u)(1+η)²)/(1+η)
```

Asymmetry is explicit: for S = −1 the preimage is half-open `(l,r]` and picks up
an extra `(1+2η)` factor, because ties resolve toward +∞.

## Consequence for FMA contraction

Steps 4 and 5 are modelled as **two independent roundings**. An FMA collapses
them into one. Critically: **one rounding is *tighter* than (1+η)², so
Theorem 1's ε bound still holds under contraction.**

Contraction therefore does *not* break the ε guarantee. What it breaks is
bit-for-bit output distribution equality, and with it any exhaustive, interval,
or enumeration argument written against the two-rounding model. See
`docs/12-refutation-and-pivot.md`.

## Deployed implementations — language and arithmetic

| Implementation | Lang | Snapping? | Fusable `a+b*c`? |
|---|---|---|---|
| Google `differential-privacy` C++ | C++ | **NO** — uses granularity/discrete-geometric | n/a |
| OpenDP `smartnoise-core` | Rust | yes | no (MPFR, and Rust never auto-fuses) |
| Covington / PSI `cc_snap.py` | Python | yes | literal `a+b*c*d`, but gmpy2 mpfr |
| IBM `diffprivlib` | Python | yes | structurally, but Python |

**No production implementation of the snapping mechanism exists in C/C++.**

## Real defects found in deployed implementations

These are violations of the table above, in shipping code:

1. **smartnoise-core precision mismatch.** `redefine_epsilon` is called with
   `precision ≥ 118`, i.e. η = 2⁻¹¹⁸, but the actual addition
   `value += (rug_lambda * u.ln()).to_f64()` is a **plain f64 add** (η = 2⁻⁵³),
   and the product is MPFR-rounded to 118 bits *then* rounded to double — a
   **double rounding**, not the single correct rounding step 4 assumes.
   The reported ε is computed against a precision the arithmetic never delivers.
   → violates #4, #5.

2. **diffprivlib silent log degradation.** `try: from crlibm import log_rn
   except ModuleNotFoundError: log_rn = np.log`. Without crlibm installed it
   silently uses a log that is **not correctly rounded**. → violates #2.

3. ~~**Covington repack.**~~ **Withdrawn — measured safe.** The repack is real:
   `_get_closest_multiple_of_Lambda` calls `struct.pack('!d', x)` on an `mpfr`,
   forcing a conversion to double. But Covington evaluates the whole of
   `cf + λ·ln(U)` at ≥118 bits and narrows **once**, where the spec rounds
   **twice** at 53 bits. One rounding of a 118-bit-accurate value is never
   further from exact: 29,914 of 200,000 draws strictly closer, **0** worse. It
   is error-*decreasing*, like FMA contraction. See `docs/40-deployed-audit.md`.

4. **Unmodelled pre/post arithmetic — all three.** Shift by the interval
   midpoint, divide by sensitivity, and their inverses are floating-point
   operations Mironov's proof **does not model at all**. Mironov's clamp is
   symmetric ±B; every implementation pre-shifts.

## Uniform draw — input space size

| Impl | Method | Domain |
|---|---|---|
| Mironov (spec) | exponent ~ Geom(.5), significand ~ U{0,1}⁵² | all D∩(0,1) |
| Covington | 1023-step geometric + 52 bits | ~2⁶² |
| smartnoise-core | 52 mantissa bits + censored geometric | ~2⁶² |
| diffprivlib | CPython full-precision recipe, reaches subnormals | all D∩(0,1) |

**Enumeration implication (validates Phase 2):** the preimage of each output
bucket is a *contiguous interval* — that is the basis of the proof itself. So
enumerate **bucket boundaries**, not the 2⁶² input space. Bucket count is
2B/Λ + 1. Exponent is effectively capped: |ln U*| ≤ 1023·ln2 ≈ 709.

## Sources disagree on

- **η**: Mironov 2⁻⁵³; Covington & smartnoise 2⁻ᵖ with p = max(118, m+2);
  IBM 2⁻⁵³. All use the proof's bound, not the theorem's rounded 2⁻⁴⁹ form.
- **why 118 bits**: worst-case precision needed for correctly-rounded log.
- **snap implementation**: Mironov/Covington/smartnoise use exact bit
  manipulation; IBM uses `value % lambda_` — exact for power-of-two Λ but a
  genuinely different algorithm reaching ties via fp comparison.
- **bounds**: Mironov symmetric ±B; all implementations pre-shift by midpoint.
