"""Phase 2 oracle: monotone boundary search.

The preimage of each output atom is a contiguous interval of U* -- that is the
structure Mironov's own proof relies on. So the search enumerates boundaries
(~62 bisection steps each) rather than the ~2^62 input space.
"""
import math
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from oracle import measure, probe, search  # noqa: E402

B, LAMBDA = 100.0, 10.0


class DoubleOrdinals(unittest.TestCase):
    """Bisection runs over the ORDERING of doubles, not their values -- 62 steps
    instead of unbounded halving. For positive doubles the IEEE bit pattern is
    monotone, so the ordinal is just that pattern."""

    def test_ordinal_round_trips(self):
        for x in (0.5, 0.1, 1e-300, 5e-324, 0.9999999999999999):
            self.assertEqual(search.from_ordinal(search.to_ordinal(x)), x)

    def test_ordinal_is_order_preserving(self):
        xs = sorted([0.5, 0.1, 1e-300, 5e-324, 0.25, 0.75])
        ords = [search.to_ordinal(x) for x in xs]
        self.assertEqual(ords, sorted(ords))

    def test_adjacent_doubles_have_adjacent_ordinals(self):
        x = 0.3
        self.assertEqual(search.to_ordinal(math.nextafter(x, math.inf)),
                         search.to_ordinal(x) + 1)


class BisectBoundary(unittest.TestCase):
    """Independent of the mechanism: a synthetic step function with a known
    transition, so a failure here is the search's fault and nothing else's."""

    def test_finds_the_exact_transition_double(self):
        cut = 0.372
        step = lambda u: 0.0 if u < cut else 1.0
        found = search.bisect_boundary(step, 0.25, 0.5)
        self.assertEqual(found, cut)

    def test_finds_a_transition_one_ulp_wide(self):
        lo = 0.4
        cut = math.nextafter(lo, math.inf)
        step = lambda u: 0.0 if u < cut else 1.0
        self.assertEqual(search.bisect_boundary(step, lo, 0.5), cut)

    def test_raises_when_the_endpoints_do_not_straddle_a_boundary(self):
        with self.assertRaises(ValueError):
            search.bisect_boundary(lambda u: 0.0, 0.25, 0.5)


class AtomSegments(unittest.TestCase):
    """The segments must exactly tile the searched interval: no gaps, no
    overlaps, and total mass equal to the interval's own. That round-trip is
    validation gate 3 in docs/20-oracle-design.md."""

    def setUp(self):
        self.m = probe.Mechanism.load()
        self.L = self.m.lambda_for(LAMBDA)
        self.u_min, self.u_max = 5e-324, 1.0

    def segments_for(self, S):
        return search.atom_segments(self.m, 1.0, B, LAMBDA, self.L, S,
                                    self.u_min, self.u_max)

    def test_segments_are_contiguous_and_cover_the_interval(self):
        for S in (+1, -1):
            segs = self.segments_for(S)
            self.assertGreater(len(segs), 1, "expected more than one atom")
            self.assertEqual(segs[0][1], self.u_min)
            self.assertEqual(segs[-1][2], self.u_max)
            for (_, _, hi), (_, lo, _) in zip(segs, segs[1:]):
                self.assertEqual(hi, lo, "gap or overlap between segments")

    def test_segment_masses_sum_to_the_whole_interval(self):
        for S in (+1, -1):
            segs = self.segments_for(S)
            total = sum((measure.interval_mass(lo, hi) for _, lo, hi in segs), F(0))
            self.assertEqual(total, measure.interval_mass(self.u_min, self.u_max))

    def test_adjacent_segments_have_different_outputs(self):
        for S in (+1, -1):
            outs = [o for o, _, _ in self.segments_for(S)]
            for a, b in zip(outs, outs[1:]):
                self.assertNotEqual(a, b)

    def test_every_segment_output_is_reproducible_from_its_interior(self):
        for S in (+1, -1):
            for out, lo, hi in self.segments_for(S):
                self.assertEqual(self.m.snap(1.0, B, LAMBDA, self.L, S, lo), out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
