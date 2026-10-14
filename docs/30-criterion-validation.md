# Validating the Signed-Error Criterion

The criterion predicts signs. The oracle measures magnitudes. This document is
the confrontation between them, and two of the predictions did not survive it.

> **Criterion.** A floating-point transformation preserves an ε-DP proof of
> Mironov's form **iff it does not increase the per-operation rounding error of
> any step the proof bounds.**

All measurements at `f(D)=1`, `f(D′)=2` (sensitivity 1), `gcc -O2
-march=x86-64-v3`, via `tools/oracle`. Reproduce with `make variants && make
oracle`.

## The table

| transformation | criterion predicts | perturbs values? | ε_realized | verdict |
|---|---|---|---|---|
| FMA contraction | safe | **yes**, 9.51% of draws | **unchanged** | **predicted correctly** |
| double rounding MPFR(118)→f64 | unsafe | **no**, 0 / 20,000 | unchanged | **structural only** |
| non-correctly-rounded libm | unsafe | **yes**, 7 / 20,000 | **unchanged** | **mispredicted** |
| reassociation (`-ffast-math`) | unsafe | **yes**, in the summation | unchanged, but **boundaries move** | **predicted correctly** |
| x87 excess precision | unsafe | **yes**, 9.14% | **unchanged**, 0/16 boundaries | **mispredicted — it is SAFE** |

Every row carries a non-vacuity guard. Three of the five rows turn on it, which
is the point of having one.

## What held

**Contraction is safe, and now proved rather than argued.** It perturbs 9.51% of
pre-snap values, perturbs values within ±64 ulps of an atom boundary, and moves
**zero** of 16 boundaries. ε is identical as an exact rational — bit for bit, not
within tolerance. Full record: `docs/21-oracle.md`.

## What did not

### Double rounding is a real violation with no measurable effect

smartnoise-core computes `MPFR(≥118) → to_f64()`: two roundings where spec step
#4 allows one. Structurally this violates the assumption. Numerically it is
**undetectable** — the chance a 118-bit intermediate rounding changes the final
53-bit result is ~`2⁻⁶⁵` per call, and 20,000 samples across the full geometric
draw found **zero** differences.

Both halves matter. The defect is real and worth reporting; the induced error is
~`2⁻⁶⁵`, far beneath the `2⁻⁵³` the proof already tolerates. This is the
"structural but not exploitable" outcome, reached by measurement rather than
assumed.

### A non-correctly-rounded libm breaks the assumption without moving ε

This platform's `log` disagrees with the correctly-rounded value on **7 of
20,000** draws. So assumption #2 does not hold for any build that links it —
which is precisely diffprivlib's state when `crlibm` is absent.

And yet ε does not move. At `λ=1, B=700` (1401 atoms), **258 atom probabilities
change** and the maximum likelihood ratio is **identical**. Mass redistributes
among atoms; the extremal ratio — which is what ε *is* — does not.

At a denser grid the perturbation does reach the boundaries: at `λ=1, B=750`,
**141 of 1490 atom boundaries move**. Still no change in ε.

### The refinement this forces

The criterion identifies where the **proof's assumptions** break. It does not
follow that the **mechanism leaks more**. Those are different claims and this
project had been eliding them:

| | |
|---|---|
| proof assumption violated | Theorem 1 no longer *applies* to that build |
| realized ε increased | the mechanism actually leaks more |

The first does not imply the second. The snapping mechanism's absorption is
strong enough that a 1-ulp perturbation almost never changes which side of a
snap boundary a value falls on — the same absorption that makes contraction safe
protects it from libm error too.

The criterion remains useful and remains correct as a statement about proofs. It
is not a predictor of realized ε, and should not be sold as one.

## The finding that was not predicted at all

> **Superseded in part by docs/74.** The ceiling stated below (`B > 744 lambda`) is the condition for a dataset at the
> centre of the range. For datasets near `-B` the support already breaks at about `372 lambda`. The examples below
> remain correct as statements about the pair (1, 2).

**Mironov's Theorem 1 side conditions permit parameters at which the mechanism is
not ε-DP for any finite ε.**

The noise is `λ·LN(U*)`, and `U*` cannot be smaller than `2⁻¹⁰⁷⁴`, so the noise
cannot reach further than

```
λ · |ln(2⁻¹⁰⁷⁴)|  =  744.44 · λ
```

Beyond that, the outer clamp never binds, and the extreme atom is fixed by the
noise reach — which **shifts with `f(D)`**. If the snap grid `Λ` does not absorb
the sensitivity-1 shift, the two datasets have different supports:

| λ | Λ | B | min atom under D | under D′ | holes |
|---|---|---|---|---|---|
| 1 | 1 | 700 | −699 | −699 | **0** |
| 1 | 1 | 800 | **−743** | **−742** | **2** |
| 0.5 | 0.5 | 400 | **−371** | **−370** | **4** |
| 10 | 16 | 20000 | −7440 | −7440 | 0 |

`λ=1, B=800` satisfies Theorem 1's stated conditions exactly — `λ < B < 2⁴⁶λ`,
i.e. `1 < 800 < 7.04×10¹³` — and the mechanism has a support mismatch. An output
reachable under `D` is impossible under `D′`. **ε = ∞.**

The stated ceiling `B < 2⁴⁶λ` sits about **10¹¹ times** beyond where the support
actually breaks. `Λ = 16` at `λ = 10` absorbs the shift and stays safe, which is
why the standing parameters never showed it — the gap opens for `Λ ≤ 1`, i.e.
`λ ≤ 1`, i.e. **ε′ ≥ 1**: the high-ε regime, which is deployed.

This has nothing to do with compilers. It is a property of the mechanism at
parameters the theorem permits.

### It is not confined to small λ

The `Λ = 16` row above is not evidence of safety, only of a grid coarse enough
to swallow the shift *at that λ*. Beyond the reach, a hole opens whenever the two
datasets' extreme pre-snap values straddle a snap boundary — which should happen
for about `sensitivity/Λ` of parameter choices per tail.

Swept over 16 values of λ from 8.0 to 15.5, all with `Λ = 16`, all at
`B = 800λ`:

| λ | extreme atoms D / D′ | holes |
|---|---|---|
| 12.5 | **−9312 / −9296** | **1** |
| 14 | **10416 / 10432** | **1** |
| the other 14 values | coincide | 0 |

**2 of 16 = 12%**, against `2·(1/16) = 12.5%` predicted. So the failure is not a
`λ ≤ 1` curiosity: once `B` exceeds the noise reach, roughly one parameter choice
in eight gives a mechanism that is not ε-DP for any finite ε, at *any* λ.

## smartnoise-core's η gap, quantified

`redefine_epsilon` inverts the bound with `η = 2⁻¹¹⁸`, while the addition that
executes is a plain f64 add delivering `η = 2⁻⁵³`. The epsilon the arithmetic can
actually **prove** is therefore larger than the one reported.

| `B/λ` | provable ε (asked 0.1) | overstatement | relative |
|---|---|---|---|
| 2⁴ | 0.1 | 5.6e-15 | 0.00% |
| 2²⁰ | 0.100000001 | 1.4e-9 | 0.00% |
| 2³⁰ | 0.1000014 | 1.4e-6 | 0.00% |
| 2⁴⁰ | 0.1014648 | 1.5e-3 | 1.46% |
| **2⁴⁶** (the ceiling) | **0.19375** | **0.09375** | **93.75%** |

At the ceiling the term `12·B·η/λ` collapses to `12·2⁴⁶·2⁻⁵³ = 0.09375` with λ
cancelling — an **additive** 0.09375, reported as ~0 because `12·B·2⁻¹¹⁸ ≈ 1e-21`.

**Correction to this project's earlier wording.** `docs/12-refutation-and-pivot.md`
calls this "a ~9% ε understatement". That is right only at `ε = 1`. The gap is
additive, so its severity scales inversely with the requested budget: at
`ε = 0.1` — a far more typical choice — the same 0.09375 is a **93.75%**
overstatement, nearly doubling the true bound.

Two things temper it, and both should be said. For realistic `B/λ` below ~10⁹ the
gap is under 1e-9 and irrelevant. And the realized ε, which the oracle measures
directly, tracks `1/λ` rather than the bound — so this is a defect in what can be
*proved*, not evidence the mechanism leaks more. The same distinction the libm
result forced.

But the regime where the η gap bites — `B/λ` near `2⁴⁶` — is ~10¹¹ times past the
noise reach, which is deep inside the territory where the support mismatch above
appears. A library willing to operate at `B = 2⁴⁶λ` has a worse problem than its
η constant.

### And no sampling method could ever have found it

The atom carrying the mismatch has probability

```
p  ≈  10⁻³²³·³
```

`1/p` **overflows a double**. Observing it once would take `10³²³` draws; at 10⁶
draws per second that is `10³¹⁰` years, against a universe age of ~`10¹⁰`. No
statistical, grey-box, or sampling-based DP audit reaches it, at any budget, ever.

The oracle finds it by *decision*, in milliseconds, because it enumerates atom
boundaries rather than sampling draws. This is the clearest demonstration so far
of why the exact method was necessary rather than merely tidy.

## Reassociation — the clearest case for the exact method

`-ffast-math` is inert on `snap_pre`: `ln_cr` is an opaque call and
`cf + sl·ln(U)` has nothing to regroup, so 0 of 40,000 values differ. That is not
a verdict on reassociation, only on this expression.

`snap_sum` supplies the missing structure — it computes `f(D)` as a
floating-point summation, the realistic shape for a DP sum query and the one
place a compiler *can* regroup. Clang vectorises that loop across SIMD lanes
under `-ffast-math` (`vaddpd` for `vaddsd`), which is a different summation
order and a different `f(D)`.

Dataset `[1.0] + [2⁻⁵³] × 15`: left-to-right absorbs every tiny term into 1.0,
while a lane-wise accumulation adds the tiny terms to *each other* first, where
they survive.

| | |
|---|---|
| **sampled** snapped outputs differing | **0 / 118** |
| **atom boundaries moved (exact)**, `λ=10, B=100` | **2 / 16** |
| **atom boundaries moved (exact)**, `λ=1, B=700` | **31 / 1402**, shifts of 9–13 ulp |
| ε_realized | **unchanged** |

**Sampling reports no effect; the oracle finds moved boundaries.** This is the
clearest demonstration in the project of the exact method seeing what sampling
cannot — and unlike the support-mismatch result, it is on the *compiler* axis,
which is where the project originally went looking.

It also vindicates the criterion's *ranking*, even though ε is absorbed in both
cases:

| transformation | direction | boundaries moved |
|---|---|---|
| FMA contraction | error-**decreasing** | **0 / 16** |
| reassociation | error-**increasing** | **2 / 16** |
| non-correctly-rounded libm | error-**increasing** | 141 / 1490 |

The error-decreasing transformation moves nothing. The error-increasing ones
move boundaries. The criterion sorts them correctly on the structural metric;
what it cannot predict is that ε survives all three.

## x87 excess precision — safe, and the criterion said otherwise

No 32-bit toolchain or Docker was needed after all: **GCC accepts `-mfpmath=387`
on x86-64** and emits genuine x87 (`fldl fmull faddl fstpl`). Two things then had
to be got right before any verdict was possible, and both defeated a first
attempt.

**1. `-fexcess-precision=standard` throws the excess precision away.** It is the
C99 default, and it stores back to 64 bits after every operation. The assembly
shows it plainly — `fstpt`/`fldt` spilling to preserve the 80-bit value under
`standard`, versus `fmull faddl fstpl` keeping it in-register under `fast`.
Without `-fexcess-precision=fast` there is no excess precision to measure.

**2. x87 rounding precision is a PROCESS-GLOBAL mode, and the oracle's host sets
it.** This is the methodological finding, and it is a genuine limitation of the
FFI design. The x87 control word's precision field decides whether intermediates
keep a 64-bit significand or round to 53 — and it belongs to the *process*, not
to the compiled artifact:

| | precision control | x87 vs SSE2 |
|---|---|---|
| standalone C harness | 3 (64-bit extended) | diverges |
| **inside CPython** | **2 (53-bit)** | **0 / 40,000** |

CPython sets the x87 control word to 53-bit, which **silently suppresses the
very transformation under test.** The first measurement returned a clean
`0 / 40,000` and would have been reported as "x87 is inert" — a vacuous null of
exactly the kind F3 taught this project to distrust, arriving through a route
nobody had anticipated. `docs/20-oracle-design.md` argues the oracle must not be
*perturbed by* the transformations it audits; x87 is the reverse case, where the
oracle's host *perturbs the mechanism*. The fix is an exported hook that sets the
control word explicitly rather than inheriting it.

### With both corrected

| | |
|---|---|
| `snap_pre` differing, x87(80-bit) vs SSE2 | **3,656 / 40,000 (9.14%)** |
| atom boundaries moved, `λ=10, B=100` | **0 / 16** |
| atom boundaries moved, `λ=1, B=700` | **0 / 1402** |
| ε_realized | **unchanged** |

And the direction, measured against a `long double` reference with 11 more bits
than either result:

| | |
|---|---|
| results differing | 29,628 / 200,000 (14.81%) |
| **x87 strictly closer to exact** | **29,628 (14.81%)** |
| **SSE2 strictly closer** | **0** |

**x87 excess precision is never worse.** It is error-*decreasing*, and therefore
**safe** — the opposite of the criterion's prediction.

### Why the criterion was wrong, and the correction

The classic x87 hazard is a *double rounding*: compute one result at 80 bits,
store it to 64, and the two-step rounding can land further from exact than
rounding once. That is error-increasing, and the criterion is right about it.

But this expression is `cf + sl·ln(U)` — **two** operations. Keeping the
intermediate at 80 bits does not add a rounding to a single result; it
*eliminates* the intermediate rounding of the product, leaving one final
rounding of the sum. That is structurally identical to an FMA, which is why the
numbers match contraction's so closely (9.14% perturbed, 0 boundaries moved).

> **Correction.** "Excess precision" is not error-increasing per se. It is
> unsafe where it adds a second rounding to a single result, and **safe where it
> removes an intermediate rounding from a multi-operation expression.** The
> criterion must be applied to the expression *as compiled*, not to the
> transformation's name.

That is the same lesson F5 taught at the source level — whether a transformation
does anything depends on the shape it is applied to — arriving now at the level
of the criterion itself.
