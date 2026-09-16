"""Phase 2: the exact realized epsilon, end to end.

This is the deliverable -- given a compiled binary and a neighbouring dataset
pair, the exact epsilon it actually realizes, with no sampling anywhere.
"""
import math
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from oracle import measure, oracle, probe  # noqa: E402

B, LAMBDA = 100.0, 10.0
ETA = F(1, 2 ** 53)          # Mironov's eta: LARGEST with 1 (+) eta == 1


def claimed_epsilon(B, lam):
    """The bound the proof derives: 1/lambda + 12*B*eta/lambda + 2*eta."""
    return F(1) / F(lam) + 12 * F(B) * ETA / F(lam) + 2 * ETA


class AtomDistribution(unittest.TestCase):
    def setUp(self):
        self.m = probe.Mechanism.load()

    def test_probabilities_sum_to_the_whole_draw(self):
        """Every atom accounted for, exactly. The total is 1 - 2^-1074 rather
        than 1 because the smallest positive double is the floor of the draw --
        the oracle reports that truncation instead of normalising it away."""
        atoms = oracle.atom_distribution(self.m, 1.0, B, LAMBDA)
        total = sum(atoms.values(), F(0))
        self.assertEqual(total, measure.interval_mass(5e-324, 1.0))

    def test_every_probability_is_an_exact_rational(self):
        atoms = oracle.atom_distribution(self.m, 1.0, B, LAMBDA)
        for p in atoms.values():
            self.assertIsInstance(p, F)

    def test_support_lies_on_the_grid_or_at_the_clamp(self):
        L = self.m.lambda_for(LAMBDA)
        for o in oracle.atom_distribution(self.m, 1.0, B, LAMBDA):
            self.assertTrue(o == B or o == -B or o == L * math.floor(o / L),
                            f"{o} is neither on the grid nor at the clamp")


class RealizedEpsilon(unittest.TestCase):
    def setUp(self):
        self.m = probe.Mechanism.load()

    def test_identical_datasets_realize_zero_epsilon(self):
        r = oracle.realized_epsilon(self.m, 1.0, 1.0, B, LAMBDA)
        self.assertEqual(r.ratio, F(1))

    def test_neighbouring_datasets_realize_a_finite_positive_epsilon(self):
        r = oracle.realized_epsilon(self.m, 1.0, 2.0, B, LAMBDA)
        self.assertNotEqual(r.ratio, math.inf)
        self.assertGreater(r.ratio, F(1))

    def test_realized_epsilon_respects_theorem_1(self):
        """Validation gate 2 of docs/20-oracle-design.md. Where the theorem
        applies, the oracle must agree with it -- an oracle that contradicts
        Mironov on the reference build is a broken oracle, not a finding."""
        r = oracle.realized_epsilon(self.m, 1.0, 2.0, B, LAMBDA)
        lo, hi = measure.ln_bounds(r.ratio)
        self.assertLessEqual(hi, claimed_epsilon(B, LAMBDA))

    def test_no_holes_on_the_reference_build(self):
        """A support mismatch would make epsilon infinite. Decided for every
        atom, not sampled."""
        r = oracle.realized_epsilon(self.m, 1.0, 2.0, B, LAMBDA)
        self.assertEqual(r.holes, [])

    def test_result_reports_the_atom_that_attains_the_maximum(self):
        r = oracle.realized_epsilon(self.m, 1.0, 2.0, B, LAMBDA)
        self.assertIn(r.worst_atom, r.atoms_d)


class BruteForceAgreement(unittest.TestCase):
    """Validation gate 1, the acceptance test. On a reduced range where every
    reachable double can be enumerated, the bisection must agree exactly with
    counting them one at a time."""

    def setUp(self):
        self.m = probe.Mechanism.load()

    def test_bisection_matches_exhaustive_enumeration(self):
        from oracle import search
        L = self.m.lambda_for(LAMBDA)
        lo, hi = 0.5, 0.5000000000001       # a few million doubles, enumerable
        for S in (+1, -1):
            segs = search.atom_segments(self.m, 1.0, B, LAMBDA, L, S, lo, hi)
            brute = {}
            u = lo
            while u < hi:
                o = self.m.snap(1.0, B, LAMBDA, L, S, u)
                brute[o] = brute.get(o, F(0)) + (F(math.nextafter(u, math.inf)) - F(u))
                u = math.nextafter(u, math.inf)
            from_search = {}
            for o, a, b in segs:
                from_search[o] = from_search.get(o, F(0)) + measure.interval_mass(a, b)
            self.assertEqual(from_search, brute)



class ContractionInvariance(unittest.TestCase):
    """The criterion's headline prediction, measured exactly rather than argued:
    FMA contraction removes a rounding, so it lands strictly inside Mironov's
    (1+eta)^2 envelope and cannot change epsilon.

    Day 0's F3 asserted something similar from a sampling null that turned out
    to be guaranteed by construction. So this test refuses to report agreement
    unless it first proves the two builds actually compute different things --
    the same non-vacuity discipline, applied to the oracle itself.
    """

    def setUp(self):
        suffix = probe._SUFFIX
        self.on = ROOT / ".build" / ("libsnap_on" + suffix)
        self.off = ROOT / ".build" / ("libsnap_off" + suffix)
        if not (self.on.exists() and self.off.exists()):
            self.skipTest("run `make libpair` first")
        self.m_on = probe.Mechanism(self.on)
        self.m_off = probe.Mechanism(self.off)

    def _perturbation_count(self, n=20000, seed=7):
        """How often the two builds disagree on the pre-snap value. Sampled
        across the whole geometric draw: a slice near U=0.5 shows almost
        nothing, because divergence concentrates where cf + sl*ln(U) ~ 0 and
        cancellation amplifies the product's rounding."""
        import random
        rng = random.Random(seed)
        diff = 0
        for _ in range(n):
            k = 1
            while rng.getrandbits(1) == 0 and k < 60:
                k += 1
            u = math.ldexp(1.0 + rng.getrandbits(52) * 2.0 ** -52, -k)
            for S in (+1, -1):
                if self.m_on.pre(1.0, B, LAMBDA, S, u) != self.m_off.pre(1.0, B, LAMBDA, S, u):
                    diff += 1
        return diff

    def test_the_two_builds_really_do_differ(self):
        """GUARD. Without this, the invariance result below means nothing."""
        self.assertGreater(self._perturbation_count(), 0,
                           "contraction is inert -- the invariance test is vacuous")

    def test_contraction_does_not_move_any_atom_boundary(self):
        from oracle import search
        L = self.m_on.lambda_for(LAMBDA)
        for S in (+1, -1):
            a = search.atom_segments(self.m_on, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            b = search.atom_segments(self.m_off, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            self.assertEqual(len(a), len(b), f"atom count differs at S={S}")
            for (o, lo_a, _), (_, lo_b, _) in zip(a, b):
                self.assertEqual(lo_a, lo_b, f"boundary of atom {o} moved at S={S}")

    def test_contraction_leaves_realized_epsilon_exactly_unchanged(self):
        r_on = oracle.realized_epsilon(self.m_on, 1.0, 2.0, B, LAMBDA)
        r_off = oracle.realized_epsilon(self.m_off, 1.0, 2.0, B, LAMBDA)
        self.assertEqual(r_on.ratio, r_off.ratio)
        self.assertEqual(r_on.atoms_d, r_off.atoms_d)

if __name__ == "__main__":
    unittest.main(verbosity=2)
