# 74 -- the epsilon = infinity theorem

PLAN 6c. docs/30 found, by example, that Mironov's Theorem 1 side conditions permit parameters at which the
snapping mechanism is not epsilon-DP for any finite epsilon. This document states the **exact condition**, proves
it, checks it against the oracle at every point previously measured, and corrects Theorem 1's side condition.

**The result changes an earlier claim.** docs/30 and docs/40 say the support breaks once `B` exceeds the noise
reach (`B > 744.44 lambda`). That is the condition for a dataset at the *centre* of the range. For a dataset near
the edge of the clamp range it breaks at about **half** that, `B > 372 lambda`. Theorem 1 states `B < 2^46 lambda`;
the true ceiling is smaller by a factor of **1.9 x 10^11**.

Reproduce: `make support` (15 tests, 5 of them against the exact oracle) and `results/support.md`. Code:
`tools/oracle/support.py`; `tools/dp-fp-check` now uses the exact condition.

## Setting

`M(c) = clamp_B( snap_L( clamp_B(c) + S * lambda * ln U ) )`, with `c = f(D)`, `S` uniform on {-1, +1}, `U` drawn
from every double in (0, 1) with mass proportional to its ulp, and `L` (Lambda) the smallest power of two `>= lambda`.
`snap_L(x) = L * floor(x/L + 1/2)`: nearest multiple, ties toward +infinity. Neighbouring values satisfy
`|c - c'| <= s` (the sensitivity, 1 after scaling), with both in `[-B, B]`. Reach `R = lambda * |ln 2^-1074|
= 744.44 lambda`.

Standing facts, all from earlier phases: the pre-snap value is monotone in `U` for each `S` (docs/20-monotonicity);
negating the noise is exact, so the bottom tail mirrors the top.

## Statement

**Theorem.** Let `lambda < B < 2^46 lambda` (Theorem 1's range). The mechanism has a pair of neighbouring values
with different supports -- so realized epsilon is infinite -- **if and only if**

    R - B  <=  L * ( ceil(B/L) - 1/2 )                                  (fails the safe condition)

Equivalently the support is intact for every neighbouring pair iff

    R - B  >  L * ( ceil(B/L) - 1/2 )                                   (safe)

When `B` is a multiple of `L` this is `B < (R + L/2)/2`: **about half the reach**. A simple sufficient condition for
every `lambda` (since `L <= 2 lambda`) is **`B <= 371 lambda`**.

The decision procedure in `support.py` does not use this real-number form; it evaluates the mechanism's own doubles
(`fl(c +- fl(lambda * ln 2^-1074))`, exact snap on rationals). The two agree except within about one ulp of the
boundary (`test_the_real_number_margin_agrees_with_the_exact_decision`).

## Proof

**Lemma 1 (extreme atoms).** Let `N = fl(lambda * |ln 2^-1074|)`, the largest noise the mechanism can add. By
monotonicity the largest pre-snap value over all draws is `fl(c + N)`, and `snap` and `clamp` are monotone, so the top
atom of the support is `T(c) = min(B, snap(fl(c + N)))` and, mirrored, the bottom atom is
`Bt(c) = max(-B, snap(fl(c - N)))`. No draw produces an atom above `T(c)` or below `Bt(c)`.

**Lemma 2 (density).** Every lattice point between `Bt(c)` and `T(c)` is attained. Consecutive doubles `u < u+` satisfy
`ln u+ - ln u = ln(1 + ulp/u) <= ln 2`, with equality only for the two smallest subnormals; multiplying by lambda and
rounding keeps consecutive noise values within `lambda ln 2 (1 + 2^-52) < lambda <= L`. For `B < 2^46 lambda` the final
addition's rounding is at most `ulp(B + R) <= lambda/64`, so consecutive pre-snap values are closer than `L` too. A
cell of width `L` between the extremes therefore contains a pre-snap value, hence the atom at its centre is reached.
(This is where the `2^46` in Theorem 1 comes from; it is not the binding constraint.)

**Necessity (support mismatch exists => condition fails).** Suppose some neighbouring pair has `T(c) != T(c')`, say
`T(c) < T(c')`. By Lemma 1 `T(c)` is the largest atom under `c`, so `T(c')` is unreachable under `c` and reachable
under `c'` (it is `T(c')` itself). The likelihood ratio at that atom is infinite. The bottom tail is symmetric.

**When can that happen?** `T` is a monotone step function of `c` on `[-B, B]`, and `T(B) = min(B, snap(B + R)) = B`
because `R > L`. If `T(-B) = B`, then `T` is the constant `B` and no pair differs. If `T(-B) < B`, `T` takes two
values, so it jumps at some `c*` in `(-B, B]`; the pair `(c* - eta, c*)` for tiny `eta <= s` is neighbouring and has
different top atoms. So a top-tail mismatch exists **iff `snap(-B + R) < B`**. Unpack it:
`snap(x) >= B  <=>  floor(x/L + 1/2) >= ceil(B/L)  <=>  x >= L (ceil(B/L) - 1/2)`. So the top tail is safe iff
`R - B >= L (ceil(B/L) - 1/2)`.

**The bottom tail, and why the safe condition is strict.** `Bt(B) = snap(B - R)` must equal `-B`. Ties go to
+infinity, so `snap(y) <= -B <=> floor(y/L + 1/2) <= -ceil(B/L) <=> y/L + 1/2 < -ceil(B/L) + 1`, a strict
inequality, i.e. `R - B > L (ceil(B/L) - 1/2)`. The top tail's non-strict version is implied. Combining both tails
gives the Theorem.

**Sufficiency (condition holds => supports equal).** Then `T = B` and `Bt = -B` for every `c`, and by Lemma 2 every
lattice point in between is attained under every `c`, so all supports are `L Z` clipped to `[-B, B]`, plus `+-B`. They
are equal. (This is support equality, a necessary condition for finite epsilon; Mironov's Theorem 1 then bounds the
ratio on that common support.) []

## Why half the reach, not the reach

The extreme atom is `c + R`, clipped at `B`. The clip binds for a dataset at `c` iff `c + R >= B`. The smallest `c`
is `-B`, where the noise has the most room left: `-B + R >= B` means `B <= R/2`. The earlier "B > reach" condition
is the one for `c = 0`, where the clip binds as soon as `B <= R`. Theorem 1 quantifies over *all* `f(D)` in
`[-B, B]`, so it needs the stronger condition.

## Checked against the oracle

`tests/test_support.py` runs the predicate and the exact oracle (docs/20, docs/21) side by side. Everything the repo
had measured before, plus new probes at the new ceiling:

| check | predicted | oracle | |
|---|---|---|---|
| docs/30 table, 4 rows (pair 1, 2) | holes at (1,800) and (0.5,400); none at (1,700) and (10,20000) | the same | agree |
| lambda sweep 8 to 15.5, Lambda 16, B = 800 lambda | breaks at 12.5 and 14.0 | breaks at 12.5 and 14.0 | **16 of 16 agree** |
| lambda = 1, B = 372, extreme pairs | intact | no holes | agree |
| lambda = 1, B = 373, extreme pairs | mismatch | holes, epsilon = infinity | agree |
| lambda in {0.5, 1, 2, 3}, B two lattice steps above the ceiling | a straddling pair exists | the oracle finds a hole in it | agree |
| lambda in {0.5, 1, 2, 3}, B at the ceiling, random pairs | none | no holes | agree |

The 2 of 16 in the sweep is a statement about the pair (1, 2), not about the mechanism: by the Theorem, the same
B = 800 lambda has a mismatching pair for *every* lambda in the sweep, because 800 lambda is more than twice the
ceiling (not run through the oracle for all 16; the extreme-pair rows above exercise the same fact).

## The corrected side condition for Theorem 1

Add to `lambda < B < 2^46 lambda`:

    R - B  >  L * ( ceil(B/L) - 1/2 ),   R = lambda * 1074 * ln 2,   L = smallest power of two >= lambda

(or the sufficient `B <= 371 lambda`). `results/support.md` tabulates the largest safe `B`: `372.00 lambda` on power-of-two
grids, `372.44 lambda` at `lambda = 10`, and so on, against a stated ceiling `1.89 x 10^11` times larger.

`tools/dp-fp-check` replaces its old test (`B > 744 lambda`) with the exact one, reports the largest safe `B`, and its
tests now include `B = 373, 400, 700` at lambda 1 (flagged; they were not before) and `B = 350, 372` (clean).

## Severity

Unchanged in kind, wider in reach. The distinguishing atom is the extreme draw, probability about `10^-323`
(docs/30): structural, not exploitable by sampling. But the affected parameter region is twice as large as reported,
and it is reached by datasets near the *edge* of the declared range, which is where bounded data commonly sits. A
deployment that sets bounds from the data range and picks `epsilon >= 1` (so `lambda <= 1`) is inside it once the
scaled bound `B` passes 372.

## Not done

* The converse of Theorem 1's bound (that realized epsilon stays below the claimed value when the safe condition
  holds) is Mironov's theorem, not re-proved here.
* Lemma 2's use of `ulp(B + R) <= lambda/64` is argued, not mechanised; the oracle checks above exercise it.
* The theorem is for the reference rounding (`ln` correctly rounded, ties to +infinity). The deployed variants'
  (smartnoise, Covington) exact extreme noise differs by a few ulps, which moves the boundary by about one ulp of `B`,
  not by a factor.
* The pair (1, 2) results of docs/30 stay correct as statements about that pair; only the framing "B must exceed 744
  lambda" is superseded.
