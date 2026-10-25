"""When does the snapping mechanism's support break? The exact condition (docs/74-support-theorem.md).

The mechanism is  M(c) = clamp_B( snap_L( clamp_B(c) + S * lam * ln U ) )  with U drawn from every double in
(0, 1). Its support is the lattice L*Z between a bottom atom and a top atom, clipped to [-B, B]. Because the
pre-snap value is monotone in U, the extremes come from the extreme noise N = fl(lam * |ln 2^-1074|):

    top(c)    = min( B, snap(fl(c + N)) )
    bottom(c) = max(-B, snap(fl(c - N)) )

Two datasets with different top or bottom atoms have different supports: the larger atom is unreachable from the
other, so realized epsilon is infinite. `pair_supports_equal` decides that for one pair; `finite_everywhere`
decides it for every neighbouring pair of values in [-B, B] (it is monotone, so two endpoints decide it);
`max_safe_B` is the largest B for which it holds.

All arithmetic is the mechanism's own doubles, with the snap done exactly on rationals, so nothing here rounds
differently from the binary the oracle measures."""
import math
from fractions import Fraction as F

#: ln(2^-1074) as the double the mechanism computes (the draw's floor is the smallest positive double). ln_cr is
#: correctly rounded, so this is the correctly rounded value, written out: math.log(5e-324) is only as good as the
#: platform's libm, and one ulp here would move every ceiling derived from it. tests/test_support.py checks it.
LN_FLOOR = float.fromhex("-0x1.74385446d71c3p+9")   # -744.4400719213812


def lattice(lam):
    """snap_lambda_for: the smallest power of two >= lam."""
    m, e = math.frexp(lam)
    return math.ldexp(1.0, e - 1) if m == 0.5 else math.ldexp(1.0, e)


def noise_reach(lam):
    """The largest noise the mechanism can add: fl(lam * |ln 2^-1074|), 744.44 * lam."""
    return lam * -LN_FLOOR


def snap(x, Lam):
    """Round to the nearest multiple of Lam, ties toward +inf, exactly (docs/10-spec.md #7)."""
    L = F(Lam)
    return float(L * ((F(x) / L + F(1, 2)).__floor__()))


def top_atom(c, B, lam, Lam):
    c = min(max(c, -B), B)
    return min(B, snap(c + noise_reach(lam), Lam))


def bottom_atom(c, B, lam, Lam):
    c = min(max(c, -B), B)
    return max(-B, snap(c - noise_reach(lam), Lam))


def pair_supports_equal(c, cp, B, lam, Lam=None):
    """Do f(D) = c and f(D') = cp have the same support? (False means epsilon = infinity.)"""
    Lam = Lam or lattice(lam)
    return (top_atom(c, B, lam, Lam) == top_atom(cp, B, lam, Lam)
            and bottom_atom(c, B, lam, Lam) == bottom_atom(cp, B, lam, Lam))


def finite_everywhere(B, lam, Lam=None):
    """True iff NO neighbouring pair of values in [-B, B] has different supports.

    top(c) and bottom(c) are monotone step functions of c, so they are constant on [-B, B] iff their endpoints
    agree: top(-B) == top(B) == B and bottom(B) == bottom(-B) == -B."""
    Lam = Lam or lattice(lam)
    return top_atom(-B, B, lam, Lam) == B and bottom_atom(B, B, lam, Lam) == -B


def condition_margin(B, lam, Lam=None):
    """The real-number form of the condition, R - B - Lam*(ceil(B/Lam) - 1/2). Support is intact iff it is > 0
    (up to the rounding of the final addition, which `finite_everywhere` does exactly)."""
    Lam = Lam or lattice(lam)
    return noise_reach(lam) - B - Lam * (math.ceil(B / Lam) - 0.5)


def max_safe_B(lam, Lam=None):
    """The largest B (to one ulp) with finite_everywhere true: the corrected ceiling of Theorem 1's side condition."""
    Lam = Lam or lattice(lam)
    lo, hi = lam, noise_reach(lam)  # lam < B is required; reach is far beyond the answer
    if not finite_everywhere(lo, lam, Lam):
        return None
    while math.nextafter(lo, math.inf) < hi:  # bisect on the double ordering
        mid = lo + (hi - lo) / 2
        if mid == lo or mid == hi:
            break
        if finite_everywhere(mid, lam, Lam):
            lo = mid
        else:
            hi = mid
    return lo
