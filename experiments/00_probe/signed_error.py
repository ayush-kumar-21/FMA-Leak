#!/usr/bin/env python3
"""Is the FUSED result closer to exact than the UNFUSED one?
If it is never worse, contraction lands inside Mironov's (1+eta)^2 envelope
and Theorem 1 still holds. Reproduces docs/12-refutation-and-pivot.md."""
import math, random
from fractions import Fraction as F

def main(n=200_000, lam=10.0, cf=1.0, seed=7):
    random.seed(seed)
    fused_better = unfused_better = tie = 0
    for _ in range(n):
        U = random.random()
        if U <= 0.0:
            continue
        L = math.log(U)                  # identical log on both paths
        exact = F(cf) + F(lam) * F(L)    # no rounding at all
        eu = abs(F(cf + lam * L) - exact)        # two roundings
        ef = abs(F(math.fma(lam, L, cf)) - exact)  # one rounding
        if   ef < eu: fused_better += 1
        elif eu < ef: unfused_better += 1
        else:         tie += 1
    return fused_better, unfused_better, tie

if __name__ == "__main__":
    fb, ub, t = main()
    n = fb + ub + t
    print(f"fused strictly closer  : {fb:6d} ({fb/n:6.2%})")
    print(f"unfused strictly closer: {ub:6d} ({ub/n:6.2%})")
    print(f"identical              : {t:6d} ({t/n:6.2%})")
    assert ub == 0, "FMA was worse somewhere -- envelope escaped, thesis changes"
    print("\nOK: FMA never worse -> inside proof envelope -> Theorem 1 holds")
