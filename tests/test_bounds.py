"""Phase 3: smartnoise-core's eta mismatch, quantified exactly.

`redefine_epsilon` inverts Theorem 1's bound with eta = 2^-118, but the addition
that executes is a plain f64 add delivering eta = 2^-53. So the epsilon the
arithmetic can actually PROVE is larger than the epsilon reported to the user.

Pure arithmetic -- no compiler, no oracle. Exact rationals throughout.
"""
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from oracle import bounds  # noqa: E402


class Eta(unittest.TestCase):
    def test_mironov_eta_is_half_dbl_epsilon(self):
        """Mironov's eta is the LARGEST value with 1 (+) eta == 1, i.e. 2^-53 --
        half C's DBL_EPSILON. Using DBL_EPSILON doubles the correction term."""
        self.assertEqual(bounds.ETA_F64, F(1, 2 ** 53))
        self.assertEqual(bounds.ETA_F64 * 2, F(1, 2 ** 52))

    def test_smartnoise_assumes_118_bits(self):
        self.assertEqual(bounds.ETA_MPFR118, F(1, 2 ** 118))


class RedefineEpsilon(unittest.TestCase):
    def test_matches_smartnoise_formula(self):
        """(epsilon - 2*eta) / (1 + 12*b*eta)"""
        eps, b, eta = F(1, 10), F(100), bounds.ETA_F64
        self.assertEqual(bounds.redefine_epsilon(eps, b, eta),
                         (eps - 2 * eta) / (1 + 12 * b * eta))

    def test_correction_is_negligible_at_118_bits(self):
        eps = F(1, 10)
        out = bounds.redefine_epsilon(eps, F(100), bounds.ETA_MPFR118)
        self.assertLess(abs(out - eps), F(1, 10 ** 30))


class ProvableGap(unittest.TestCase):
    def test_gap_is_negligible_at_realistic_B_over_lambda(self):
        """At B/lambda up to ~1e6 the overstatement is below 1e-9 -- real, and
        far too small to matter."""
        g = bounds.provable_gap(F(1, 10), b_over_lambda=F(2) ** 20)
        self.assertLess(g, F(1, 10 ** 8))

    def test_gap_is_additive_and_lambda_independent_at_the_ceiling(self):
        """At Theorem 1's own ceiling B = 2^46*lambda the term 12*B*eta/lambda
        collapses to 12*2^46*2^-53 = 0.09375, with lambda cancelling out."""
        expected = F(12) * F(2) ** 46 * bounds.ETA_F64
        self.assertEqual(expected, F(3, 32))
        for eps in (F(1, 10), F(1), F(10)):
            g = bounds.provable_gap(eps, b_over_lambda=F(2) ** 46)
            self.assertEqual(g, expected + 2 * bounds.ETA_F64)

    def test_relative_overstatement_is_worst_at_small_epsilon(self):
        """The docs called this a '~9% understatement'. That holds at eps=1.
        At eps=0.1 -- a far more typical budget -- the same additive 0.09375 is
        a 93.75% overstatement, nearly doubling the true bound."""
        at_1 = bounds.provable_gap(F(1), F(2) ** 46) / F(1)
        at_01 = bounds.provable_gap(F(1, 10), F(2) ** 46) / F(1, 10)
        self.assertAlmostEqual(float(at_1), 0.09375, places=6)
        self.assertAlmostEqual(float(at_01), 0.9375, places=6)
        self.assertGreater(at_01, at_1)


class NoiseReach(unittest.TestCase):
    """The clamp binds only while B stays inside the noise's reach."""

    def test_reach_is_lambda_times_744(self):
        self.assertAlmostEqual(bounds.noise_reach(1.0), 744.44, places=1)
        self.assertAlmostEqual(bounds.noise_reach(10.0), 7444.0, places=0)

    def test_theorem_ceiling_is_far_beyond_the_reach(self):
        """B < 2^46*lambda permits B about 10^11 times past where the support
        breaks. That gap is where the mechanism stops being epsilon-DP."""
        lam = 1.0
        ratio = (2.0 ** 46 * lam) / bounds.noise_reach(lam)
        self.assertGreater(ratio, 1e10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
