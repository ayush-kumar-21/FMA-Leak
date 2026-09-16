"""Phase 2 oracle: exact rational measurement. No compiler involved anywhere in
this file -- measure.py never imports probe.py, which is what lets these run as
pure arithmetic (docs/20-oracle-design.md)."""
import math
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from oracle import measure  # noqa: E402


class IntervalMass(unittest.TestCase):
    """Pr[u] = ulp(u), so over a contiguous run of doubles the mass telescopes
    to hi - lo exactly. This is the identity the whole oracle rests on."""

    def test_top_binade_carries_half_the_mass(self):
        self.assertEqual(measure.interval_mass(0.5, 1.0), F(1, 2))

    def test_second_binade_carries_a_quarter(self):
        self.assertEqual(measure.interval_mass(0.25, 0.5), F(1, 4))

    def test_mass_is_exact_across_a_binade_boundary(self):
        self.assertEqual(measure.interval_mass(0.25, 1.0), F(3, 4))

    def test_single_double_has_mass_equal_to_its_ulp(self):
        a = 0.3
        b = math.nextafter(a, math.inf)
        self.assertEqual(measure.interval_mass(a, b), F(b) - F(a))

    def test_mass_is_a_Fraction_not_a_float(self):
        self.assertIsInstance(measure.interval_mass(0.1, 0.2), F)

    def test_empty_interval_has_zero_mass(self):
        self.assertEqual(measure.interval_mass(0.5, 0.5), F(0))

    def test_rejects_inverted_interval(self):
        with self.assertRaises(ValueError):
            measure.interval_mass(0.75, 0.25)


class AtomProbability(unittest.TestCase):
    """An atom's preimage is one contiguous U* interval per sign, and S is
    uniform over {-1, +1}, so the atom's mass averages the two halves."""

    def test_averages_the_two_sign_branches(self):
        p = measure.atom_probability(plus=[(0.5, 1.0)], minus=[(0.25, 0.5)])
        self.assertEqual(p, F(1, 2) * F(1, 2) + F(1, 2) * F(1, 4))

    def test_sums_multiple_segments_within_one_branch(self):
        p = measure.atom_probability(plus=[(0.5, 0.75), (0.75, 1.0)], minus=[])
        self.assertEqual(p, F(1, 2) * F(1, 2))


class Epsilon(unittest.TestCase):
    def test_identical_distributions_give_zero_epsilon(self):
        d = {0.0: F(1, 2), 16.0: F(1, 2)}
        eps, worst = measure.epsilon(d, dict(d))
        self.assertEqual(eps, F(1))          # the RATIO is 1; ln(1) = 0
        self.assertEqual(measure.ln_bounds(eps)[0], 0.0)

    def test_reports_the_largest_ratio_and_which_atom(self):
        p = {0.0: F(1, 2), 16.0: F(1, 4)}
        q = {0.0: F(1, 4), 16.0: F(1, 4)}
        eps, worst = measure.epsilon(p, q)
        self.assertEqual(eps, F(2))
        self.assertEqual(worst, 0.0)

    def test_ratio_is_taken_in_whichever_direction_is_larger(self):
        p = {0.0: F(1, 4)}
        q = {0.0: F(1, 2)}
        eps, _ = measure.epsilon(p, q)
        self.assertEqual(eps, F(2))          # not F(1, 2)

    def test_ln_bounds_are_tight_enough_to_pin_a_single_double(self):
        """The bracket straddles the TRUE ln 2, which is not math.log(2): that
        double is 0.693147180559945286..., about 2.3e-17 BELOW the true value.
        So the right assertion is not `lo <= math.log(2)` -- it is that the
        bracket is narrow enough that both ends round to the same double, and
        that double is the one libm returns."""
        lo, hi = measure.ln_bounds(F(2))
        self.assertLess(lo, hi)
        self.assertLess(hi - lo, F(1, 10 ** 18))
        self.assertEqual(float(lo), math.log(2))
        self.assertEqual(float(hi), math.log(2))

    def test_ln_bounds_actually_contain_the_true_value(self):
        """Independent of libm: exp(lo) < ratio < exp(hi), checked in exact
        rationals via a high-precision Decimal round trip."""
        from decimal import Decimal, localcontext
        lo, hi = measure.ln_bounds(F(2))
        with localcontext() as ctx:
            ctx.prec = 60
            self.assertLess(Decimal(lo.numerator) / Decimal(lo.denominator), Decimal(2).ln())
            self.assertGreater(Decimal(hi.numerator) / Decimal(hi.denominator), Decimal(2).ln())


class Holes(unittest.TestCase):
    """An atom reachable under D but not under D' is a support mismatch:
    epsilon is infinite. No sampling method can establish a zero."""

    def test_detects_an_atom_present_in_one_distribution_only(self):
        p = {0.0: F(1, 2), 16.0: F(1, 2)}
        q = {0.0: F(1)}
        self.assertEqual(measure.find_holes(p, q), [16.0])

    def test_no_holes_when_supports_match(self):
        p = {0.0: F(1, 2), 16.0: F(1, 2)}
        q = {0.0: F(1, 4), 16.0: F(3, 4)}
        self.assertEqual(measure.find_holes(p, q), [])

    def test_epsilon_is_infinite_when_a_hole_exists(self):
        p = {0.0: F(1, 2), 16.0: F(1, 2)}
        q = {0.0: F(1)}
        eps, worst = measure.epsilon(p, q)
        self.assertEqual(eps, math.inf)
        self.assertEqual(worst, 16.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
