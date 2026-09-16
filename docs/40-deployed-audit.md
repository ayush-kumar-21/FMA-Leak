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

The condition is `B/λ > 744.44` together with a grid `Λ` too fine to absorb the
sensitivity shift — roughly `2·sensitivity/Λ` of parameter choices in that
regime, measured at 12% for `Λ=16` in `docs/30-criterion-validation.md`. It needs
`ε ≳ 1`, because `Λ` is the smallest power of two `≥ λ = 1/ε′`.

This is a property of Mironov's mechanism at parameters **Theorem 1's stated side
conditions permit** (`λ < B < 2⁴⁶λ` allows `B/λ` up to `7×10¹³`). diffprivlib
inherits it. It is not a diffprivlib coding error.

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

**Not reported.** Per `PLAN.md` Phase 4, coordinated disclosure precedes any
public writeup, and this repository is private. Before publishing:

1. Report defect 2 to IBM diffprivlib (it is the one that voids a guarantee),
   with the six-line reproduction above and the severity assessment.
2. Report the same structural issue as a mechanism-level gap, since it is
   Mironov's mechanism rather than one library's bug — smartnoise-core and
   Covington/PSI implement the same mechanism and are likely affected.
3. Defect 1 (the crlibm fallback) is worth an issue but voids nothing; it can go
   public sooner.

Making this repository public would publish all of the above.

## Not yet audited

| target | status |
|---|---|
| smartnoise-core (Rust) | η gap quantified from source in `docs/30-criterion-validation.md`; no runnable harness yet |
| Covington / PSI `cc_snap.py` | `struct.pack` mpfr→double repack unexamined |
| Google `differential-privacy` C++ | different mechanism (granularity / discrete-geometric), not yet run through the ledger |
| unmodelled shift/scale ops | diffprivlib uses **6** FP operations Mironov's proof does not model — `value/sensitivity`, two subtractions, then an add, a multiply and an add on the way back. Identified, not yet measured |
