"""Exact rational measurement for the Phase 2 oracle.

Nothing here is compiled, and nothing here imports `probe`. That is deliberate.
An oracle whose own arithmetic is subject to the transformations it audits --
contraction, reassociation, excess precision -- cannot be trusted about them.
Every number below is an unbounded-integer `Fraction`, so no compiler flag on the
mechanism's build can perturb a single one of them. See docs/20-oracle-design.md.
"""
import math
from decimal import Decimal, localcontext
from fractions import Fraction as F


def interval_mass(lo, hi):
    """Pr[U* in [lo, hi)] under Mironov's ulp-proportional draw.

    The draw gives each double probability equal to its ulp, and
    ulp(u) = next(u) - u, so over a contiguous run of doubles the sum
    telescopes: the interval's whole mass is hi - lo, exactly. There is no
    per-binade summation and no accumulated error, because there is no
    accumulation. `Fraction(float)` is exact, so this is integer arithmetic.
    """
    if hi < lo:
        raise ValueError("inverted interval: [%r, %r)" % (lo, hi))
    return F(hi) - F(lo)


def atom_probability(plus, minus):
    """Mass of one output atom, averaged over the sign.

    S is uniform over {-1, +1}. Each branch is a list of (lo, hi) segments in
    U* space -- more than one only where clamping splits the preimage.
    """
    def branch(segments):
        return sum((interval_mass(a, b) for a, b in segments), F(0))

    return F(1, 2) * branch(plus) + F(1, 2) * branch(minus)


def find_holes(p, q):
    """Atoms reachable under `p` but not under `q`.

    A support mismatch makes epsilon infinite -- the catastrophic failure mode
    floating-point DP mechanisms exist to prevent. Decided exactly for every
    atom: no sampling method can establish that a probability is zero.
    """
    return [o for o, m in sorted(p.items()) if m > 0 and q.get(o, F(0)) == 0]


def epsilon(p, q):
    """Largest likelihood ratio between two atom distributions, exactly.

    Returns (ratio, atom); epsilon itself is ln(ratio), bracketed by `ln_bounds`.
    The ratio stays an exact Fraction so the result is auditable, and ln is
    applied once at the end to an exact input rather than accumulated.
    """
    holes = find_holes(p, q) + find_holes(q, p)
    if holes:
        return math.inf, holes[0]

    worst, at = F(1), None
    for o in set(p) | set(q):
        a, b = p.get(o, F(0)), q.get(o, F(0))
        if a == 0 and b == 0:
            continue
        ratio = a / b if a > b else b / a
        if ratio > worst:
            worst, at = ratio, o
    return worst, at


def ln_bounds(ratio, prec=60):
    """Rational bounds bracketing ln(ratio).

    ln is the only irrational step in the pipeline. Rather than round it into a
    float and lose the exactness the rest of the oracle maintains, compute it at
    `prec` significant digits and return an interval that provably contains the
    true value. Callers that want a float can take the midpoint knowing the
    width.
    """
    if ratio == math.inf:
        return (math.inf, math.inf)
    r = F(ratio)
    if r == 1:
        return (F(0), F(0))
    with localcontext() as ctx:
        ctx.prec = prec
        centre = F((Decimal(r.numerator) / Decimal(r.denominator)).ln())
    # libmpdec rounds correctly at ctx.prec significant digits; 10 digits of
    # slack is far more than the two roundings above can consume.
    err = F(10) ** -(prec - 10)
    return (centre - err, centre + err)
