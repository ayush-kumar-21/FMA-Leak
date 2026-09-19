"""Phase 4: smartnoise-core's snapping arithmetic, ported and audited.

The port is validated against smartnoise's OWN pinned vectors first. Nothing is
concluded from an unchecked port.
"""
import ctypes
import math
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from oracle import probe, smartnoise as sn  # noqa: E402


class PortIsFaithful(unittest.TestCase):
    """smartnoise's own test vectors, from runtime-rust/src/utilities/mod.rs
    `mod test_get_closest_multiple_of_lambda`. All 65 must reproduce."""

    INPUTS = [-30.01, -2.51, -1.01, -0.76, -0.51, -0.26, 0.0,
              0.26, 0.51, 0.76, 1.01, 2.51, 30.01]
    EXPECTED = {
        -2: [-30., -2.5, -1.0, -0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 2.5, 30.0],
        -1: [-30., -2.5, -1.0, -1.0, -0.5, -0.5, 0.0, 0.5, 0.5, 1.0, 1.0, 2.5, 30.0],
        0:  [-30., -3.0, -1.0, -1.0, -1.0, -0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 3.0, 30.0],
        1:  [-30., -2.0, -2.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, 2.0, 30.0],
        2:  [-32., -4.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 4.0, 32.0],
    }

    def test_reproduces_all_65_pinned_vectors(self):
        for m, outs in self.EXPECTED.items():
            for x, want in zip(self.INPUTS, outs):
                self.assertEqual(sn.get_closest_multiple_of_lambda(x, m), want,
                                 f"m={m}, x={x}")

    def test_their_vectors_never_exercise_an_exact_tie(self):
        """0.51 and 0.26, never 0.5 or 0.25 -- so their suite does not pin the
        tie direction at all. That is why the next class had to be written."""
        for m in self.EXPECTED:
            lam = 2.0 ** m
            for x in self.INPUTS:
                frac = abs(F(x) / F(lam)) % 1
                self.assertNotEqual(frac, F(1, 2), f"m={m}, x={x} IS a tie")


class TieDirectionDeviatesFromTheSpec(unittest.TestCase):
    """Spec step #7 requires ties -> +inf. smartnoise decides the rounding on
    the DECOMPOSED magnitude with the sign carried separately, which rounds ties
    AWAY FROM ZERO. The two agree for positive values and differ for negative."""

    def snap_ref(self, x, lam):
        m = probe.Mechanism(ROOT / ".build" / ("libsnap_cr" + probe._SUFFIX))
        m._lib.snap_round.restype = ctypes.c_double
        m._lib.snap_round.argtypes = [ctypes.c_double, ctypes.c_double]
        return m._lib.snap_round(x, lam)

    def setUp(self):
        if not (ROOT / ".build" / ("libsnap_cr" + probe._SUFFIX)).exists():
            self.skipTest("run `make variants` first")

    def test_positive_ties_agree_with_the_spec(self):
        for x in (8.0, 24.0, 40.0):
            self.assertEqual(sn.get_closest_multiple_of_lambda(x, 4),
                             self.snap_ref(x, 16.0), f"x={x}")

    def test_negative_ties_do_not(self):
        """-8 -> -16 under smartnoise; the spec requires 0."""
        for x, spec in ((-8.0, 0.0), (-24.0, -16.0), (-40.0, -32.0)):
            self.assertEqual(self.snap_ref(x, 16.0), spec)
            self.assertNotEqual(sn.get_closest_multiple_of_lambda(x, 4), spec)

    def test_the_rule_is_round_half_away_from_zero(self):
        for x in (8.0, 24.0, 40.0, -8.0, -24.0, -40.0):
            got = sn.get_closest_multiple_of_lambda(x, 4)
            self.assertEqual(abs(got), abs(x) + 8.0, f"x={x}")
            self.assertEqual(math.copysign(1, got), math.copysign(1, x))


class EtaMismatch(unittest.TestCase):
    def test_precision_is_at_least_118(self):
        for eps in (0.01, 0.1, 1.0, 10.0):
            self.assertGreaterEqual(sn.compute_precision(eps), 118)

    def test_reported_epsilon_is_effectively_the_requested_one(self):
        """At eta = 2^-118 the correction is ~1e-35, so lambda is 1/epsilon."""
        reported, _ = sn.provable_vs_reported(0.1, 100.0)
        self.assertEqual(reported, F(0.1))

    def test_the_provable_epsilon_exceeds_the_reported_one(self):
        reported, provable = sn.provable_vs_reported(0.1, 100.0)
        self.assertGreater(provable, reported)

    def test_the_gap_is_negligible_at_realistic_bounds(self):
        reported, provable = sn.provable_vs_reported(0.1, 100.0)
        self.assertLess(provable - reported, F(1, 10 ** 13))

    def test_the_gap_is_severe_at_the_theorems_ceiling(self):
        """B = 2^46 * lambda, the largest Theorem 1 permits. The additive
        0.09375 nearly doubles a requested epsilon of 0.1."""
        eps = 0.1
        b = float(2 ** 46 * (1 / eps))
        reported, provable = sn.provable_vs_reported(eps, b)
        self.assertGreater(provable / reported, F(19, 10))


if __name__ == "__main__":
    unittest.main(verbosity=2)
