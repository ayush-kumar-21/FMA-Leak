# Coordinated Disclosure — Drafts

> **STATUS: UNSENT DRAFTS.** Nothing here has been reported to anyone. Sending is
> the repository owner's decision, not the analysis's. Publishing this repository
> would publish all three findings, so that decision and the public/private
> decision are the same decision.

Three findings across two libraries, in descending order of seriousness. Each
draft is written to be sent as-is, states the severity honestly including what is
*not* at risk, and offers the fix rather than just the complaint.

## Ordering and rationale

| # | finding | recipient | severity | send |
|---|---|---|---|---|
| 1 | support mismatch, ε = ∞ at accepted parameters | IBM diffprivlib | guarantee void, **not exploitable** | first, privately |
| 2 | snap tie direction deviates from the spec | OpenDP smartnoise-core | structural, negligible mass | with #1 or after |
| 3 | reported ε computed at η = 2⁻¹¹⁸, delivered at 2⁻⁵³ | OpenDP smartnoise-core | proof gap, negligible below `B/λ ≈ 10⁹` | with #2 |

Finding 1 is the only one that voids a guarantee, so it goes first and alone if
resources are limited. It is **not** a live exploit — the distinguishing output
has probability ~10⁻³²³ — and the draft says so explicitly, because overstating
it would be both wrong and counterproductive.

Findings 2 and 3 are mechanism/reporting defects with no practical impact. They
are worth reporting for correctness, not urgency.

**None of these is an emergency. None warrants an embargo request.** A normal
private issue, or a security contact if the project prefers, is proportionate.

---

## Draft 1 — IBM diffprivlib

**To:** diffprivlib maintainers (GitHub Security Advisory, or a private issue)
**Subject:** Snapping mechanism: support mismatch makes ε unbounded at some accepted parameters

Hello,

While studying floating-point behaviour in snapping-mechanism implementations, I
found a parameter regime where `diffprivlib.mechanisms.Snapping` does not
satisfy ε-differential privacy for any finite ε. I do not believe it is
exploitable, and I explain why below — I am reporting it as a correctness issue
rather than an urgent vulnerability.

**Reproduction** (diffprivlib 0.6.6):

```python
from diffprivlib.mechanisms import snapping as sn

def extreme(f, bit):
    m = sn.Snapping(epsilon=1.0, sensitivity=1.0, lower=-800.0, upper=800.0)
    m._uniform_sampler = lambda: 5e-324     # the smallest positive double
    m._getrandbits = lambda bits: bit
    return m.randomise(f)

extreme(1.0, 0)   # -> -744.0
extreme(2.0, 0)   # -> -742.0
```

The two datasets are neighbours at sensitivity 1. `-744.0` is reachable under one
and **impossible** under the other, so the likelihood ratio at that output is
unbounded. `Snapping(epsilon=2.0, sensitivity=1, lower=-500, upper=500)`
mismatches in both tails.

**Cause.** The noise is `λ·ln(U*)` and `U*` cannot be smaller than `2⁻¹⁰⁷⁴`, so
the noise cannot reach beyond `λ·|ln(2⁻¹⁰⁷⁴)| ≈ 744.44·λ`. Once the scaled bound
exceeds that, the outer clamp can never bind, and the extreme output atom is
determined by the noise rather than by the bound — so it shifts with `f(D)`. If
the snap grid `Λ` does not absorb the sensitivity shift, the supports differ.

This is a property of Mironov's mechanism at parameters his Theorem 1 permits
(`λ < B < 2⁴⁶λ` allows `B/λ` up to ~7×10¹³, against a reach of ~744), so
diffprivlib inherits it rather than causing it. Other implementations of the same
mechanism are likely affected.

**Severity — why I think this is not urgent.** The distinguishing output requires
the single smallest positive double out of ~2⁶² draws; its probability is
~10⁻³²³, and its reciprocal overflows a `float64`. No adversary can reach it, and
no sampling-based audit could have found it. Differential privacy is a worst-case
guarantee, so the mechanism does fail the definition as stated — but user data is
not at risk in any practical sense.

**Suggested fix.** A parameter check at construction, rejecting (or warning on)
`B > 744·λ`, where `B` is the bound after scaling to sensitivity 1. Clamping the
noise to the bound before the snap would also work. I am happy to open a PR for
either.

I have not published this and will follow your preference on timing and
attribution.

---

## Draft 2 — OpenDP smartnoise-core

**To:** smartnoise-core / OpenDP maintainers
**Subject:** Snapping: tie direction and the η used for `redefine_epsilon`

Hello,

Two observations about the snapping mechanism in smartnoise-core. Neither is a
practical vulnerability; both are correctness issues against Mironov's published
construction. I have not reported them anywhere else.

**1. `get_closest_multiple_of_lambda` rounds ties away from zero.**

Mironov's §5.2 specifies `⌊·⌉` as rounding to the nearest multiple of `Λ` **with
ties toward +∞**. The implementation decides the rounding on the decomposed
magnitude with the sign carried separately, which rounds ties away from zero:

| x, Λ = 16 | smartnoise | spec |
|---|---|---|
| 8, 24, 40 | 16, 32, 48 | 16, 32, 48 (agree) |
| −8 | −16 | **0** |
| −24 | −32 | **−16** |
| −40 | −48 | **−32** |

The existing tests in `mod test_get_closest_multiple_of_lambda` use inputs like
`0.51` and `0.26` and so never exercise an exact midpoint, which is presumably
why it has not surfaced.

It is reachable rather than theoretical: an output atom's boundary *is* the
midpoint whenever the midpoint is representable. At `B = 100, λ = 10` I measure 7
of 16 atom boundaries landing on exact ties, together carrying ~5.1×10⁻¹⁷ of
probability — roughly 0.4% of the `12Bη/λ` slack the bound already allows. So the
practical impact is nil, but the partition implemented is not the partition the
Lemma analyses, and the proof's `S = −1` asymmetry argument is stated in terms of
ties resolving toward `+∞`.

**2. `redefine_epsilon` is evaluated at η = 2⁻¹¹⁸, the addition delivers 2⁻⁵³.**

`compute_precision` returns `118.max(…)`, so `redefine_epsilon` computes the
correction with `η = 2⁻¹¹⁸`. The arithmetic that executes is

```rust
value += (to_rug!(sign * lambda) * u_star_sample.ln()).to_f64();
```

— a plain `f64` addition, delivering `η = 2⁻⁵³`. The reported ε is therefore
computed against a precision the arithmetic does not provide.

The gap is additive and negligible in normal use: below `B/λ ≈ 10⁹` it is under
1e-9. It only becomes material near Theorem 1's own ceiling `B = 2⁴⁶λ`, where
the term reaches 0.09375 — which at a requested ε of 0.1 would nearly double the
provable bound. (That regime is also far outside the noise reach discussed in the
diffprivlib report, so it has other problems.)

Separately, `.to_f64()` after a 118-bit MPFR rounding is a double rounding where
the proof assumes one correctly-rounded step. I measured no observable difference
from it — the probability that a 118-bit intermediate rounding changes the final
53-bit result is ~2⁻⁶⁵ — so I mention it for completeness rather than as a defect
worth acting on.

Happy to supply the measurement code or open PRs.

---

## What to say about method, if asked

The findings came from an exact post-compilation oracle that computes a
mechanism's realized ε from atom boundaries rather than by sampling — which is
why the 10⁻³²³ support mismatch was findable at all. That work is a compiler-design
course project; there is no publication yet, and none is planned before these are
reported and fixed.
