# Deployed-Code Audit

The ledger (`docs/11-ledger.md`) and the oracle (`docs/21-oracle.md`) applied to
shipping code. Everything below was run against an installed release, not read
off a repository page.

> **Handling.** This document records a support-mismatch defect in IBM
> diffprivlib that voids the ε-DP guarantee at parameters the library accepts.
> It is not publicly reported. Per `PLAN.md` Phase 4, coordinated disclosure
> comes before any public writeup, and this repository is private. See
> "Disclosure status" at the end.

## IBM diffprivlib 0.6.6 — `diffprivlib/mechanisms/snapping.py`

Installed from PyPI with `pip install diffprivlib`. No source patched.

### What is correct

Worth stating, because the project's earlier notes implied otherwise:

| assumption | finding |
|---|---|
| #9 `Λ` smallest power of two ≥ λ | `_get_nearest_power_of_2`, bit manipulation — correct |
| #7 ties → +∞ | correct. `value % lambda_` with Python's **floored** modulo gives the remainder the divisor's sign, so ties resolve upward for negatives too. A different algorithm from the spec's bit manipulation, arriving at the same answer — **0 mismatches / 12** against the reference implementation |
| #3 `S ⊗ λ` exact | `(-1) ** unif_bit` is an exact int, so the sign multiply contributes no error |
| #4, #5 one multiply, one add | `scale * (S * log_rn(U))` then `value_clamped + laplace` — the sign folds in exactly, so the scale multiply is one rounding and the add is one more |
| **η** | **correct.** `np.finfo(float).epsneg` is `2⁻⁵³`, which is Mironov's η — the *largest* value with `1 ⊕ η = 1`, half C's `DBL_EPSILON`. Contrast smartnoise-core's `2⁻¹¹⁸`, a factor of `2⁶⁵` off |

### Defect 1 — assumption #2 is violated by default

```python
try:
    from crlibm import log_rn
except ModuleNotFoundError:
    log_rn = np.log          # NOT correctly rounded
```

On a clean `pip install diffprivlib`, `crlibm` is **not** a dependency, so the
fallback is **active**. Measured against a correctly-rounded `LN` (MPFR with a
Ziv loop, itself validated against libmpdec):

| | |
|---|---|
| draws where `np.log` disagrees | **87 / 50,000 (0.174%)** |
| worst relative error | **2.213e-16** |
| bound the proof assumes | `2⁻⁵³ = 1.110e-16` |
| exceeds it? | **yes, by 2×** |

`np.log` is accurate to ~1 ulp; the proof needs 0.5 ulp. The substitution happens
at import time with no warning, and the docstring only says crlibm gives "the
most faithful implementation".

**Effect on realized ε: none measured.** Running the oracle on diffprivlib's own
code at `epsilon=0.1, bounds=[-100,100]`, with `np.log` and again with a
correctly-rounded `ln`:

```
np.log fallback (default)  atoms 15  holes none  eps_realized = 0.09999999999998753
correctly-rounded ln       atoms 15  holes none  eps_realized = 0.09999999999998753
```

Identical. The snap absorbs the perturbation — the same result Phase 3 found for
contraction and for libm generally. **The proof's assumption is broken; the
mechanism is not observably leakier.** Those are different claims
(`docs/30-criterion-validation.md`).

### Defect 2 — support mismatch: ε is infinite at accepted parameters

This one is not about floating-point error at all, and it is the serious finding.

The noise is `λ·LN(U*)`, and `U*` cannot be smaller than `2⁻¹⁰⁷⁴`, so the noise
cannot reach past `744.44·λ`. Once the bound exceeds that reach the clamp never
binds, and the extreme output atom is fixed by the noise — which **shifts with
`f(D)`**.

Reproduced through the **public API**, forcing only the two RNG entry points:

```python
m = Snapping(epsilon=1.0, sensitivity=1.0, lower=-800.0, upper=800.0)
m._uniform_sampler = lambda: 5e-324      # the extreme draw
m._getrandbits = lambda bits: 0
m.randomise(1.0)   # -> -744.0
m.randomise(2.0)   # -> -742.0
```

| constructor arguments | extreme outputs, `f(D)=1` | `f(D)=2` | holes |
|---|---|---|---|
| `epsilon=0.1, bounds=[-100,100]` | — | — | 0 |
| `epsilon=1.0, bounds=[-700,700]` | — | — | 0 |
| **`epsilon=1.0, bounds=[-800,800]`** | `{−744, 746}` | `{−742, 746}` | **1** |
| **`epsilon=2.0, bounds=[-500,500]`** | `{−371, 373}` | `{−370, 374}` | **2** |

`−744` is reachable under `D` and **impossible** under `D′`. An output with
`p_D(o) > 0` and `p_D′(o) = 0` means the likelihood ratio is unbounded:
**ε = ∞**. The mechanism is not ε-DP for any finite ε at those arguments, and the
library accepts them without complaint.

> **Correction (docs/74).** For a dataset at the centre of the range the condition is `B/λ > 744.44`; for datasets near
> `−B` it is already `B/λ > 372`. The statement below is the centre-of-range case.

The condition is `B/λ > 744.44` together with a grid `Λ` too fine to absorb the
sensitivity shift — roughly `2·sensitivity/Λ` of parameter choices in that
regime, measured at 12% for `Λ=16` in `docs/30-criterion-validation.md`. It needs
`ε ≳ 1`, because `Λ` is the smallest power of two `≥ λ = 1/ε′`.

This is a property of Mironov's mechanism at parameters **Theorem 1's stated side
conditions permit** (`λ < B < 2⁴⁶λ` allows `B/λ` up to `7×10¹³`). diffprivlib
inherits it. It is not a diffprivlib coding error.

### Defect 3 — the unmodelled shift inflates sensitivity above 1

Mironov clamps symmetrically about zero at sensitivity 1 and models **no** shift
or scale. diffprivlib does six floating-point operations the proof never bounds:

```python
value_scaled = value / self.sensitivity                       # forward
return value_scaled - self._bound - (self.lower / self.sensitivity)
return (value + self._bound) * self.sensitivity + self.lower  # reverse
```

They are not exact. A round trip through them loses up to **2048 ulps (11 bits)**
of `f(D)` — worst for values near zero against a large bound, where subtracting
`_bound` shifts the exponent and discards the low significand.

That alone might be harmless: coarsening the input before adding noise does not
leak more. The problem is what it does to **sensitivity**, which Theorem 1
assumes is exactly 1 *after* scaling:

| bounds | sensitivity | max post-shift `\|Δ\|` | exceeds 1? | of 40,000 pairs |
|---|---|---|---|---|
| `[-100, 100]` | 1 | `1.0000000000000142` | **yes** | 50 |
| `[0, 200]` | 1 | `1.0000000000000142` | **yes** | 167 |
| `[-100, 100]` | 3 | `1.0000000000000071` | **yes** | 1003 |
| `[-100, 100]` | 0.1 | `1.0000000000002274` | **yes** | 866 |

For neighbouring inputs exactly `sensitivity` apart, the shifted pair can end up
**more than 1 apart**. The proof's central assumption is violated by an operation
the proof does not model, so nothing in the bound accounts for it.

**And it is the only defect audited that measurably increases realized ε.**
Running the oracle on diffprivlib at `epsilon=0.1, bounds=[-100,100]`:

| neighbouring pair | post-shift `\|Δ\|` | ε_realized | headroom |
|---|---|---|---|
| `f=1, f′=2` | `1` | `0.09999999999998752942` | `1.248e-14` |
| `f=−28.219…, f′=−27.219…` | `1.0000000000000142` | `0.099999999999989944` | `1.007e-14` |

The inflated pair consumes `2.41e-15` more of the budget. Contraction, the libm
fallback and the double rounding all left ε **bit-identical**; this one moves it.
The signed-error criterion flags exactly this — an error-*increasing* operation —
and here the oracle agrees with it.

It stays inside the bound. Where the inflation occurs it costs roughly **9–11%**
of the `12Bη/λ` slack the proof already carries. At `B = 10⁴` and `10⁶` no
inflated pair turned up in 30,000 samples, though the shift is still inexact
there — finding one needs inputs whose low bits survive into the shifted
exponent, which uniform sampling rarely produces. No claim is made that the
fraction is constant in `B`; it was measured at two values, not derived.

## Severity

| | |
|---|---|
| guarantee | **void** — ε = ∞, not merely larger than claimed |
| trigger | `ε ≳ 1` and `(upper−lower)/2 > 744·λ`; ordinary constructor arguments |
| probability of the distinguishing output | **~10⁻³²³** |
| draws to observe it once | ~10³²³, i.e. 10³¹⁰ years at 10⁶/s |
| exploitable? | **no** |

DP is a worst-case guarantee, so a mechanism admitting an impossible-under-`D′`
output **fails the definition** regardless of how rare that output is. But an
adversary cannot reach it: the distinguishing event has probability below the
smallest positive double's reciprocal.

**Assessment: structural, not exploitable.** Real, worth fixing, and not an
emergency. The honest framing is that the *proof* does not hold at those
parameters, not that user data is at risk.

The fix is a parameter check — reject `B > 744·λ`, or clamp the noise to the
bound — and it belongs upstream in the mechanism, not in any one library.

## Disclosure status

**Not reported.** Send-ready drafts are in `docs/41-disclosure-draft.md`.
Coordinated disclosure precedes any public writeup, and this repository is
private. Before publishing:

1. Report defect 2 to IBM diffprivlib (it is the one that voids a guarantee),
   with the six-line reproduction above and the severity assessment.
2. Report the same structural issue as a mechanism-level gap, since it is
   Mironov's mechanism rather than one library's bug — smartnoise-core and
   Covington/PSI implement the same mechanism and are likely affected.
3. Defect 1 (the crlibm fallback) is worth an issue but voids nothing; it can go
   public sooner.

Making this repository public would publish all of the above.

## OpenDP smartnoise-core

Source fetched from `opendp/smartnoise-core @ develop`. Rust, so it is **ported**
rather than linked -- and the port is validated against smartnoise's own pinned
test vectors (all 65, from `mod test_get_closest_multiple_of_lambda`) before
anything is concluded from it.

### The eta mismatch, confirmed verbatim

```rust
pub fn compute_precision(epsilon: f64) -> Result<u32> {
    Ok(118.max(get_smallest_greater_or_eq_power_of_two(epsilon)? + 2) as u32)
}
pub fn redefine_epsilon(epsilon: f64, b: f64, precision: u32) -> f64 {
    let eta = (-(precision as f64)).exp2();          // eta = 2^-118
    (epsilon - 2.0 * eta) / (1.0 + 12.0 * b * eta)
}
```
```rust
// runtime-rust/src/utilities/noise.rs, apply_snapping_noise
value += (to_rug!(sign * lambda) * u_star_sample.ln()).to_f64();
```

Four roundings on that one line: MPFR `ln` at 118 bits, MPFR multiply at 118,
`.to_f64()` narrowing 118 -> 53 (a **double rounding**, spec step #4 allows one),
and a plain f64 `+=` delivering `eta = 2^-53` against the `2^-118` the reported
epsilon was computed with. Quantified in `docs/30-criterion-validation.md`:
negligible below `B/lambda ~ 1e9`, an additive **0.09375** at the theorem's
ceiling.

### A second deviation, not previously reported: the tie direction

`get_closest_multiple_of_lambda` snaps by bit manipulation, as the spec requires.
But it makes the rounding decision on the **decomposed magnitude**, with the sign
carried separately -- so a tie rounds **away from zero**, where Mironov's step #7
requires ties toward **+infinity**.

| x | smartnoise | spec | |
|---|---|---|---|
| 8, 24, 40 | 16, 32, 48 | 16, 32, 48 | agree |
| **-8** | **-16** | **0** | **differ** |
| **-24** | **-32** | **-16** | **differ** |
| **-40** | **-48** | **-32** | **differ** |

Their own test suite does not catch this: its inputs are `0.51` and `0.26`, never
an exact midpoint, so the tie direction is never exercised.

**And it is reachable.** An atom boundary *is* the midpoint whenever the midpoint
is representable -- the boundary draw is the first `U` whose pre-snap value rounds
up. At `B=100, lambda=10`:

| | |
|---|---|
| atom boundaries that are exact ties | **7 / 16**, all at negative pre-snap values |
| probability mass assigned to a different atom | **5.083e-17** |
| the proof's own slack, `12*B*eta/lambda` | 1.332e-14 |

So the two rules disagree on about **0.4% of the proof's error budget** worth of
probability. Real, reachable, and small -- and it means the partition smartnoise
implements is not the partition Mironov's Lemma analyses. `docs/10-spec.md`
records that the proof's `S = -1` branch picks up an extra `(1+2eta)` factor
*because* ties resolve toward `+inf`; under round-half-away-from-zero that
asymmetry argument does not apply as written.

**Verdict: structural.** The mechanism remains a valid partition and the mass
involved is far below the bound's slack, but it is not the mechanism the proof
analyses, and the deviation is invisible to smartnoise's own tests.

## Covington / PSI -- `cc_snap.py`

Source: `ctcovington/floating_point @ master`,
`snapping_mechanism/implementation/cc_snap.py`.

The whole mechanism is one line:

```python
gmpy2.get_context().precision = self.precision            # >= 118
inner_result = self._clamp(mechanism_input_scaled, self._B_scaled)              + (sign * 1/self.epsilon_prime * crlibm.log_rn(u_star_sample))
inner_result_rounded = self._get_closest_multiple_of_Lambda(inner_result, self._m)
```

`sign` is an `mpfr`, so the whole expression evaluates at >= 118 bits. Then
`_get_closest_multiple_of_Lambda` calls `_double_to_bin`, which is
`struct.pack('!d', x)` -- and packing an `mpfr` as a `'d'` forces a conversion
to double. **The repack this project alleged is real and confirmed.**

### But the verdict on it was wrong

`docs/10-spec.md` lists this as defect 3, "reintroducing an unmodelled
mpfr->double rounding before the snap -> violates #7". Measured, it is the
opposite:

| | |
|---|---|
| results differing from the spec's two-rounding path | 29,914 / 200,000 (14.96%) |
| **Covington strictly closer to exact** | **29,914** |
| **spec's two 53-bit roundings strictly closer** | **0** |

Covington evaluates the whole of `cf + lambda*ln(U)` at 118 bits and narrows
**once**. The spec rounds twice at 53. One rounding of a 118-bit-accurate value
is never further from exact than two roundings at 53, so the repack is
**error-decreasing, hence safe** -- the same structure that makes FMA
contraction and x87 excess precision safe.

It also distinguishes Covington from smartnoise cleanly, which is worth stating
because the two look superficially alike:

| | where the narrowing happens | 53-bit roundings |
|---|---|---|
| spec | n/a | 2 |
| **Covington** | after the add | **1** |
| smartnoise | `.to_f64()` on the product, *then* a f64 `+=` | 2 |

smartnoise narrows the product and then adds in double; Covington adds first and
narrows the sum. Same ingredients, opposite verdicts.

**Correction recorded.** `docs/10-spec.md` defect 3 is withdrawn. The snap itself
is exact bit manipulation and satisfies step #7; the conversion before it belongs
to the #4/#5 chain and improves it.

## Google `differential-privacy` (C++)

Source: `google/differential-privacy @ main`, `cc/algorithms/distributions.cc`.

**It does not implement snapping.** The string appears once in the entire
mechanisms header, in a comment. Applying the ledger to what it does use is
instructive precisely because there is almost nothing to fill in:

```cpp
double LaplaceDistribution::Sample() {
  sample = geometric_distro_->Sample();          // an INTEGER
  sign = GetBoolean();
  const int64_t signed_sample = sign ? sample : -sample;
  return signed_sample * granularity_;           // int64 * power of two
}
```

with `granularity_ = GetNextPowerOfTwo(diversity / 2^40)`.

| assumption | Google |
|---|---|
| #1 ulp-proportional `U*` draw | **n/a** -- discrete geometric over integers |
| #2 correctly rounded `LN` | **n/a** -- there is no logarithm |
| #3, #4 sign and scale multiply | **exact** -- `int64 * power-of-two double` is exact for \|sample\| < 2^53 |
| #7 snap | **n/a** -- the output is already on the granularity grid |
| #9 `Lambda` a power of two | granularity **is** a power of two |

The ledger is nearly empty because the noise never passes through a rounding.
Google's design **avoids** the problem class rather than bounding it: generate
the noise as an integer, scale by a power of two, and every intermediate is
exactly representable. Their own comment says as much -- *"Rounding and adding
the noise to result is a privacy-safe operation (for noise of moderate
magnitude, i.e. < 2^53)"*.

That is the strongest practical answer to this whole project's question. A
mechanism with no floating-point noise path has no floating-point assumptions for
a compiler to violate. The signed-error criterion has nothing to say about it,
which is the correct outcome.

## Not yet audited

| target | status |
|---|---|
| smartnoise-core (Rust) | η gap quantified from source in `docs/30-criterion-validation.md`; no runnable harness yet |
| Covington / PSI `cc_snap.py` | `struct.pack` mpfr→double repack unexamined |
| Google `differential-privacy` C++ | different mechanism (granularity / discrete-geometric), not yet run through the ledger |
| unmodelled shift/scale ops | diffprivlib uses **6** FP operations Mironov's proof does not model — `value/sensitivity`, two subtractions, then an add, a multiply and an add on the way back. Identified, not yet measured |
