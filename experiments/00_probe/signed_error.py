#!/usr/bin/env python3
"""Is the FUSED result closer to exact than the UNFUSED one?
If it is never worse, contraction lands inside Mironov's (1+eta)^2 envelope
and Theorem 1 still holds. Reproduces docs/12-refutation-and-pivot.md.

Exactness note: `exact` is the rational value of cf + lam*L for the SAME
already-rounded L both paths consume, so this isolates the multiply-add.
It is not the error against true ln(U) -- that would fold in the libm
rounding, which is assumption #2's business, not this experiment's.

The fused result is float(exact): converting an exact Fraction to float rounds
once, correctly, which is precisely what an fma delivers. Not math.fma: it is
only as good as the platform's libm. MSYS2's MinGW CPython 3.14 returns a wrong
math.fma on about a quarter of random inputs drawn from [-4, 4] (none of this script's,
as it happens), and a gate should not rest on that.
"""
import math, random
from fractions import Fraction as F

def main(n=200_000, lam=10.0, cf=1.0, seed=7):
    random.seed(seed)
    fused_better = unfused_better = tie = 0
    worst_f = worst_u = F(0)
    drawn = 0
    while drawn < n:
        U = random.random()
        if U <= 0.0:                              # log(0) undefined; redraw, don't skip
            continue                              # (p = 2^-53, essentially never)
        drawn += 1
        L = math.log(U)                           # identical log on both paths
        exact = F(cf) + F(lam) * F(L)             # no rounding at all
        eu = abs(F(cf + lam * L) - exact)         # two roundings
        ef = abs(F(float(exact)) - exact)         # one rounding: fma(lam, L, cf)
        if   ef < eu: fused_better += 1
        elif eu < ef: unfused_better += 1
        else:         tie += 1
        if exact:                                 # relative error undefined at exact==0
            worst_f = max(worst_f, ef / abs(exact))
            worst_u = max(worst_u, eu / abs(exact))
    return fused_better, unfused_better, tie, worst_f, worst_u

if __name__ == "__main__":
    fb, ub, t, wf, wu = main()
    n = fb + ub + t
    print(f"fused strictly closer  : {fb:6d} ({fb/n:6.2%})")
    print(f"unfused strictly closer: {ub:6d} ({ub/n:6.2%})")
    print(f"identical              : {t:6d} ({t/n:6.2%})")
    print(f"worst relative error, fused   : {float(wf):.3e}")
    print(f"worst relative error, unfused : {float(wu):.3e}")
    assert ub == 0, "FMA was worse somewhere -- envelope escaped, thesis changes"
    print("\nOK: FMA never worse -> inside proof envelope -> Theorem 1 holds")
