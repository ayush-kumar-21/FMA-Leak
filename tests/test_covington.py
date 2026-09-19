"""Phase 4: Covington / PSI's mpfr->double repack.

This project alleged (docs/10-spec.md defect 3) that the repack "reintroduces an
unmodelled mpfr->double rounding before the snap" and violates step #7. It is
real, and the verdict was backwards. These tests pin the correction.

Pure arithmetic in exact rationals -- no gmpy2, no crlibm, no compiler.
"""
import math
import random
import unittest
from fractions import Fraction as F


def round_to_p(fr, p):
    """Round an exact Fraction to p significant bits, nearest-even."""
    if fr == 0:
        return F(0)
    sign = 1 if fr > 0 else -1
    a = abs(fr)
    e = a.numerator.bit_length() - a.denominator.bit_length()
    if F(2) ** e > a:
        e -= 1
    shift = p - 1 - e
    scaled = a * F(2) ** shift
    n = scaled.numerator // scaled.denominator
    rem = scaled - n
    if rem > F(1, 2) or (rem == F(1, 2) and n % 2):
        n += 1
    return sign * F(n) * F(2) ** -shift


def spec_path(cf, lam, L):
    """Mironov: two roundings at 53 bits -- one multiply, one add."""
    return F(cf + lam * L)


def covington_path(cf, lam, L, precision=118):
    """gmpy2 context at >=118 bits for the whole expression, then a single
    narrowing to double when struct.pack('!d', ...) sees the mpfr."""
    prod = round_to_p(F(lam) * F(L), precision)
    total = round_to_p(F(cf) + prod, precision)
    return F(float(round_to_p(total, 53)))


def smartnoise_path(cf, lam, L, precision=118):
    """smartnoise narrows the PRODUCT (`.to_f64()`) and then does a plain f64
    add -- two 53-bit roundings, where Covington has one."""
    prod = float(round_to_p(round_to_p(F(lam) * F(L), precision), 53))
    return F(cf + prod)


class RepackIsErrorDecreasing(unittest.TestCase):
    N = 20000

    def setUp(self):
        random.seed(7)
        self.draws = []
        while len(self.draws) < self.N:
            u = random.random()
            if u > 0:
                self.draws.append(math.log(u))

    def test_covington_is_never_further_from_exact_than_the_spec(self):
        cf, lam = 1.0, 10.0
        worse = differ = 0
        for L in self.draws:
            exact = F(cf) + F(lam) * F(L)
            s, c = spec_path(cf, lam, L), covington_path(cf, lam, L)
            if s != c:
                differ += 1
            if abs(c - exact) > abs(s - exact):
                worse += 1
        self.assertGreater(differ, 0, "paths identical -- comparison vacuous")
        self.assertEqual(worse, 0, "Covington was further from exact somewhere")

    def test_the_two_paths_really_do_differ(self):
        """GUARD. Without this the result above is meaningless."""
        cf, lam = 1.0, 10.0
        differ = sum(1 for L in self.draws
                     if spec_path(cf, lam, L) != covington_path(cf, lam, L))
        self.assertGreater(differ, self.N // 10)

    def test_smartnoise_narrows_earlier_and_gains_nothing(self):
        """The structural difference between the two libraries: Covington adds
        then narrows (one 53-bit rounding), smartnoise narrows then adds (two).
        Same ingredients, opposite verdicts."""
        cf, lam = 1.0, 10.0
        sn_matches_spec = sum(1 for L in self.draws
                              if smartnoise_path(cf, lam, L) == spec_path(cf, lam, L))
        self.assertGreater(sn_matches_spec, int(0.99 * self.N),
                           "smartnoise's path should track the spec's two roundings")


if __name__ == "__main__":
    unittest.main(verbosity=2)
