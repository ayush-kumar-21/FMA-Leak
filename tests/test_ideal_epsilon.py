"""What epsilon does ZivSnap realize, exactly, and is it build-independent?

The same oracle that audited the reference build audits ZivSnap, through the same
`snap` entry point, so the comparison cannot favour the new mechanism by
measuring it differently. Needs `make lib certified`.

Three claims, each with a guard so it cannot pass by measuring nothing:

  1. Every atom boundary of ZivSnap equals the IDEAL mechanism's, checked against
     an independent 60-digit `decimal` evaluation (not MPFR, not the oracle).
  2. ZivSnap's exact rational likelihood ratio is IDENTICAL across five builds,
     including two with worst-case error injected; the uncertified path's is not.
  3. ZivSnap's epsilon exceeds 1/lambda by a few eta, flat in B, where Mironov's
     budget grows as 12*B*eta/lambda and the reference build uses much of it.
"""
import math
import platform
import sys
import unittest
from decimal import Decimal, getcontext
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from oracle import bounds, measure, oracle, probe, search, zivsnap  # noqa: E402

SUFFIX = {"Windows": ".dll", "Darwin": ".dylib"}.get(platform.system(), ".so")
ETA = bounds.ETA_F64
BUILDS = ("0", "off", "fm", "p", "m")
getcontext().prec = 60


def lib(name):
    p = ROOT / ".build" / name
    if not p.exists():
        raise unittest.SkipTest("run `make lib certified` first")
    return p


def ideal(f, B, Lam, lam, S, U):
    """round(clamp(f) + S*lambda*ln U) in 60-digit arithmetic, ties up, clamped."""
    cf = max(-B, min(B, f))
    y = Decimal(cf) + Decimal(S * lam) * Decimal(U).ln()
    n = (y / Decimal(Lam) + Decimal("0.5")).to_integral_value(rounding="ROUND_FLOOR")
    return max(-B, min(B, float(n * Decimal(Lam))))


def excess(m, f0, f1, B, lam):
    """epsilon - 1/lambda, exactly, as a Fraction."""
    r = oracle.realized_epsilon(m, f0, f1, B, lam)
    lo, hi = measure.ln_bounds(r.ratio)
    return (lo + hi) / 2 - F(1) / F(lam).limit_denominator(10 ** 6), r


class IdealEpsilon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = probe.Mechanism.load(lib("libsnap" + SUFFIX))
        cls.zs = {n: zivsnap.ZivSnap(lib("libzs_%s%s" % (n, SUFFIX))) for n in BUILDS}
        cls.fast = {n: zivsnap.Uncertified(lib("libzs_%s%s" % (n, SUFFIX))) for n in ("0", "p", "m")}

    def test_1_every_atom_boundary_is_the_ideal_mechanisms(self):
        B, lam, f = 100.0, 10.0, 1.0
        m = self.zs["0"]
        Lam = m.lambda_for(lam)
        checked = 0
        for S in (1, -1):
            segs = search.atom_segments(m, f, B, lam, Lam, S, 5e-324, 1.0)
            self.assertGreater(len(segs), 5, "too few atoms -- guard")
            for (out0, _, _), (out1, b, _) in zip(segs, segs[1:]):
                below = search.from_ordinal(search.to_ordinal(b) - 1)
                self.assertEqual(ideal(f, B, Lam, lam, S, below), out0)
                self.assertEqual(ideal(f, B, Lam, lam, S, b), out1)
                checked += 1
        print("\n  atom boundaries confirmed against the 60-digit reference: %d" % checked, file=sys.stderr)

    def test_2_epsilon_is_identical_across_builds_and_the_uncertified_path_is_not(self):
        B, lam = 100.0, 10.0
        for f0, f1 in ((1.0, 2.0), (0.37, 1.37), (-55.5, -54.5)):
            ratios = {n: oracle.realized_epsilon(m, f0, f1, B, lam).ratio for n, m in self.zs.items()}
            self.assertEqual(len(set(ratios.values())), 1, "ZivSnap's ratio depends on the build")
        # guard: the same injection must move the uncertified path's exact ratio
        fr = {n: oracle.realized_epsilon(m, 1.0, 2.0, B, lam).ratio for n, m in self.fast.items()}
        self.assertGreater(len(set(fr.values())), 1, "injection changed nothing -- test vacuous")

    def test_3_excess_over_laplace_is_small_and_does_not_grow_with_B(self):
        rows = []
        for B, lam, f0, f1 in ((100.0, 10.0, 1.0, 2.0), (100.0, 10.0, 0.37, 1.37),
                               (20.0, 1.0, 0.37, 1.37), (100.0, 1.0, 1.0, 2.0),
                               (400.0, 1.0, 0.37, 1.37)):
            ez, rz = excess(self.zs["0"], f0, f1, B, lam)
            er, _ = excess(self.ref, f0, f1, B, lam)
            claimed = bounds.theorem1_bound(lam, B, ETA) - F(1) / F(lam).limit_denominator(10 ** 6)
            self.assertEqual(rz.holes, [], "support mismatch at B=%g lam=%g" % (B, lam))
            self.assertLessEqual(ez, er, "ZivSnap is not tighter than the reference here")
            self.assertLessEqual(ez, 8 * ETA, "excess above 8 eta -- empirical bound broken")
            self.assertLess(ez, claimed)
            rows.append((B, lam, float(er / ETA), float(ez / ETA), float(claimed / ETA)))
        print("\n  excess over 1/lambda, units of eta=2^-53", file=sys.stderr)
        print("  %5s %4s %9s %9s %10s" % ("B", "lam", "ref", "ZivSnap", "claimed"), file=sys.stderr)
        for r in rows:
            print("  %5g %4g %9.1f %9.1f %10.0f" % r, file=sys.stderr)

    def test_4_the_spec_level_support_mismatch_is_inherited_not_fixed(self):
        """B > lambda*744.44: the clamp can never bind and epsilon is infinite for
        EVERY implementation, ideal arithmetic included. ZivSnap does not and cannot
        fix a defect in the spec's stated parameter range."""
        B, lam = 800.0, 1.0
        self.assertGreater(B, bounds.noise_reach(lam))
        r = oracle.realized_epsilon(self.zs["0"], 1.0, 2.0, B, lam)
        self.assertEqual(r.ratio, math.inf)
        self.assertNotEqual(r.holes, [])


if __name__ == "__main__":
    unittest.main()
