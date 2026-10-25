"""The exact support condition (docs/74-support-theorem.md), checked against the exact oracle.

The pure tests need nothing built; the oracle tests need `make variants`."""
import math
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from oracle import oracle, probe, support as S  # noqa: E402


class TheCondition(unittest.TestCase):
    def test_the_noise_reach_is_744_lambda(self):
        self.assertAlmostEqual(S.noise_reach(1.0), 744.4400719213812, places=9)

    def test_the_floor_is_the_correctly_rounded_log_whatever_the_libm(self):
        """The mechanism takes LN(2^-1074) from ln_cr, which is correctly rounded. The oracle, the checker and
        the bound arithmetic must use that same double, not whatever this platform's math.log returns: with a
        libm that is one ulp off here, every ceiling they report would move with it."""
        import importlib
        from decimal import Decimal, localcontext
        from fractions import Fraction
        from unittest import mock
        from oracle import bounds, check
        with localcontext() as ctx:
            ctx.prec = 60
            cr = float(Fraction(Decimal(5e-324).ln()))
        self.assertEqual(S.LN_FLOOR, cr)
        try:
            with mock.patch("math.log", lambda *a: -700.0):          # a libm that is badly wrong
                for m in (S, check, bounds):
                    importlib.reload(m)
                self.assertEqual((S.LN_FLOOR, check.NOISE_REACH, bounds.noise_reach(1.0)), (cr, -cr, -cr))
        finally:
            for m in (S, check, bounds):
                importlib.reload(m)

    def test_snap_ties_go_to_plus_infinity(self):
        self.assertEqual(S.snap(0.5, 1.0), 1.0)
        self.assertEqual(S.snap(-0.5, 1.0), 0.0)
        self.assertEqual(S.snap(1.4999999999999998, 1.0), 1.0)

    def test_lattice_is_the_smallest_power_of_two_at_or_above_lambda(self):
        self.assertEqual([S.lattice(x) for x in (0.5, 0.75, 1.0, 1.5, 3.0, 10.0, 16.0)], [0.5, 1.0, 1.0, 2.0, 4.0, 16.0, 16.0])

    def test_the_ceiling_is_372_lambda_on_a_power_of_two_grid(self):
        for lam in (0.25, 0.5, 1.0, 2.0, 4.0, 8.0):
            self.assertEqual(S.max_safe_B(lam), 372.0 * lam, lam)

    def test_one_ulp_above_the_ceiling_breaks_it(self):
        for lam in (0.5, 1.0, 3.0, 10.0, 12.5):
            Bm = S.max_safe_B(lam)
            self.assertTrue(S.finite_everywhere(Bm, lam), lam)
            self.assertFalse(S.finite_everywhere(math.nextafter(Bm, math.inf), lam), lam)

    def test_the_real_number_margin_agrees_with_the_exact_decision(self):
        r = random.Random(3)
        for _ in range(400):
            lam = r.choice([0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 12.5])
            B = r.uniform(lam * 1.01, lam * 760)
            margin = S.condition_margin(B, lam)
            if abs(margin) > 1e-6:  # inside 1e-6 the final addition's rounding can decide it
                self.assertEqual(S.finite_everywhere(B, lam), margin > 0, (lam, B, margin))

    def test_it_is_monotone_in_B(self):
        for lam in (1.0, 3.0, 12.5):
            Bm = S.max_safe_B(lam)
            for B in (lam * 1.5, Bm / 2, Bm):
                self.assertTrue(S.finite_everywhere(B, lam))
            for B in (Bm * 1.01, Bm * 1.5, 700 * lam, 2.0 ** 46 * lam / 2):
                self.assertFalse(S.finite_everywhere(B, lam))

    def test_theorem_1s_stated_range_is_far_too_generous(self):
        """lambda < B < 2^46 lambda is the stated side condition; the true ceiling is ~372 lambda."""
        lam = 1.0
        self.assertLess(S.max_safe_B(lam) / math.ldexp(lam, 46), 1e-10)

    def test_371_lambda_is_a_sufficient_condition_for_every_lambda(self):
        r = random.Random(8)
        for _ in range(300):
            lam = math.exp(r.uniform(math.log(1e-3), math.log(1e6)))
            self.assertTrue(S.finite_everywhere(371.0 * lam, lam), lam)

    def test_a_pair_inside_the_clamp_range_can_be_fine_while_the_worst_pair_is_not(self):
        # lambda = 1, B = 700: the old ceiling (744) says fine, and the pair (1, 2) is fine ...
        self.assertTrue(S.pair_supports_equal(1.0, 2.0, 700.0, 1.0))
        # ... but the pair (-700, -699) has different supports.
        self.assertFalse(S.pair_supports_equal(-700.0, -699.0, 700.0, 1.0))


def _mech():
    path = ROOT / ".build" / ("libsnap_cr" + probe._SUFFIX)
    if not path.exists():
        raise unittest.SkipTest("run `make variants` first (%s missing)" % path.name)
    return probe.Mechanism(path)


class AgainstTheOracle(unittest.TestCase):
    """The condition is a prediction; the oracle measures the support of the compiled mechanism exactly."""

    @classmethod
    def setUpClass(cls):
        cls.m = _mech()

    def holes(self, c, cp, B, lam):
        return bool(oracle.realized_epsilon(self.m, c, cp, B, lam).holes)

    def test_the_four_rows_of_the_earlier_table(self):
        for lam, B in ((1.0, 700.0), (1.0, 800.0), (0.5, 400.0), (10.0, 20000.0)):
            self.assertEqual(not S.pair_supports_equal(1.0, 2.0, B, lam), self.holes(1.0, 2.0, B, lam), (lam, B))

    def test_all_sixteen_points_of_the_lambda_sweep(self):
        breaking = []
        for i in range(16):
            lam = 8.0 + i * 0.5
            B = 800.0 * lam
            predicted = not S.pair_supports_equal(1.0, 2.0, B, lam)
            self.assertEqual(predicted, self.holes(1.0, 2.0, B, lam), lam)
            if predicted:
                breaking.append(lam)
        self.assertEqual(breaking, [12.5, 14.0])

    def test_the_worst_pair_breaks_at_the_ceiling_the_theorem_gives(self):
        # lambda = 1: B = 372 is intact for the extreme pair, B = 373 is not.
        self.assertFalse(self.holes(-372.0, -371.0, 372.0, 1.0))
        self.assertFalse(self.holes(371.0, 372.0, 372.0, 1.0))
        self.assertTrue(self.holes(-373.0, -372.0, 373.0, 1.0))
        self.assertTrue(self.holes(372.0, 373.0, 373.0, 1.0))

    def test_across_lambda_the_straddling_pair_found_by_the_condition_is_a_hole(self):
        for lam in (0.5, 1.0, 2.0, 3.0):
            Lam = S.lattice(lam)
            B = S.max_safe_B(lam) + 2 * Lam
            step = Lam / 4
            cs = [-B + j * step for j in range(int(4 * Lam / step) + 8)]
            pair = next(((a, b) for a, b in zip(cs, cs[1:]) if not S.pair_supports_equal(a, b, B, lam, Lam)), None)
            self.assertIsNotNone(pair, lam)
            self.assertTrue(self.holes(pair[0], pair[1], B, lam), (lam, pair))

    def test_below_the_ceiling_no_pair_has_a_hole(self):
        r = random.Random(5)
        for lam in (0.5, 1.0, 2.0, 3.0):
            Lam = S.lattice(lam)
            B = S.max_safe_B(lam)
            for _ in range(3):
                c = r.uniform(-B, B - Lam / 4)
                self.assertFalse(self.holes(c, c + Lam / 4, B, lam), (lam, c))


if __name__ == "__main__":
    unittest.main()
