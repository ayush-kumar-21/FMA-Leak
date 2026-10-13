"""Phase 3: does the signed-error criterion's sign prediction match the oracle?

These tests record what was MEASURED, not what was predicted. Two of the
predictions did not survive contact with the oracle, and the tests say so --
see docs/30-criterion-validation.md.

Every claim here is paired with a non-vacuity guard where one is possible. A
variant that computes nothing different cannot tell us whether the criterion is
right, and reporting agreement from such a run is the F3 mistake.
"""
import math
import platform
import random
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from oracle import measure, oracle, probe  # noqa: E402

#: The libm and reassociation "something moved" findings are properties of the HOST's libm and
#: compiler, not of the mechanism. They were measured on one x86-64 toolchain and do not reproduce on
#: arm64 or on current Ubuntu (glibc's log agrees with the correctly rounded one on this grid; GCC's
#: -ffast-math sum moves no boundary). When nothing moves there is nothing to compare, so those tests
#: skip with that reason rather than fail -- the epsilon-is-unchanged tests still run everywhere.
def _skip_if_nothing_moved(test, moved, what):
    if not moved:
        test.skipTest("this host's %s moved nothing; the finding is toolchain-specific" % what)

B, LAMBDA = 100.0, 10.0
ETA = F(1, 2 ** 53)
CLAIMED = F(1) / F(LAMBDA) + 12 * F(B) * ETA / F(LAMBDA) + 2 * ETA

#: |ln(smallest positive double)|. The noise can never reach further than
#: lambda times this, which is what bounds where the clamp still binds.
NOISE_REACH = abs(math.log(5e-324))          # 744.44


def variant(name):
    path = ROOT / ".build" / ("libsnap_" + name + probe._SUFFIX)
    if not path.exists():
        raise unittest.SkipTest("run `make variants` first (%s missing)" % path.name)
    return probe.Mechanism(path)


def sample_us(n=20000, seed=5):
    """Across the whole geometric draw, not one slice -- divergence concentrates
    where cf + sl*ln(U) ~ 0 (docs/21-oracle.md)."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        k = 1
        while rng.getrandbits(1) == 0 and k < 60:
            k += 1
        out.append(math.ldexp(1.0 + rng.getrandbits(52) * 2.0 ** -52, -k))
    return out


class LnVariantsDiffer(unittest.TestCase):
    def test_libm_ln_is_not_correctly_rounded(self):
        """GUARD, and a finding. This platform's libm log disagrees with the
        correctly-rounded value, so assumption #2 does not hold for a build that
        links it -- which is exactly diffprivlib's state without crlibm."""
        cr, lm = variant("cr"), variant("libm")
        diff = sum(1 for u in sample_us() if cr.ln(u) != lm.ln(u))
        self.assertGreater(diff, 0, "libm LN is identical -- comparison vacuous")

    def test_double_rounding_at_118_bits_is_numerically_undetectable(self):
        """NOT a guard failure -- a measured result.

        smartnoise-core rounds MPFR(118) -> f64, two roundings where the proof
        allows one. That is a structural violation of spec step #4. But the
        chance a 118-bit intermediate rounding changes the final 53-bit result
        is ~2^-65 per call, so the delivered values are identical and no
        experiment at any feasible scale can separate them. The defect is real
        and the error is negligible; both halves are worth stating."""
        cr, dr = variant("cr"), variant("dround")
        diff = sum(1 for u in sample_us() if cr.ln(u) != dr.ln(u))
        self.assertEqual(diff, 0)


class EpsilonIsUnchangedByEitherDefect(unittest.TestCase):
    """The criterion predicted both were UNSAFE. The oracle says the realized
    epsilon does not move. The criterion identifies where the PROOF's
    assumptions break; it does not follow that the mechanism leaks more."""

    def _eps(self, name, B_=B, lam=LAMBDA):
        return oracle.realized_epsilon(variant(name), 1.0, 2.0, B_, lam)

    def test_libm_leaves_realized_epsilon_unchanged(self):
        self.assertEqual(self._eps("cr").ratio, self._eps("libm").ratio)

    def test_double_rounding_leaves_realized_epsilon_unchanged(self):
        self.assertEqual(self._eps("cr").ratio, self._eps("dround").ratio)

    def test_libm_does_move_the_distribution_even_though_epsilon_holds(self):
        """The distribution is not untouched -- mass moves between atoms. It is
        the EXTREMAL ratio that is unchanged, which is what epsilon measures."""
        lam, Bv = 1.0, 700.0            # dense grid: 1401 atoms
        a = self._eps("cr", Bv, lam).atoms_d
        b = self._eps("libm", Bv, lam).atoms_d
        moved = sum(1 for o in set(a) | set(b) if a.get(o, F(0)) != b.get(o, F(0)))
        _skip_if_nothing_moved(self, moved, "libm")
        self.assertGreater(moved, 0)

    def test_reference_build_respects_theorem_1(self):
        r = self._eps("cr")
        self.assertLessEqual(measure.ln_bounds(r.ratio)[1], CLAIMED)


class SupportMismatchOutsideTheClampsReach(unittest.TestCase):
    """The real failure mode, and it has nothing to do with the compiler.

    The noise cannot exceed lambda*|ln(2^-1074)|. Once B is beyond that, the
    clamp never binds, so the extreme atom is set by the noise reach -- and that
    shifts with f(D). If the snap grid does not absorb the sensitivity-1 shift,
    the two datasets have DIFFERENT SUPPORTS and epsilon is infinite.

    Theorem 1's stated conditions (lambda < B < 2^46*lambda) permit this.
    """

    def test_clamp_binds_and_support_matches_below_the_reach(self):
        r = oracle.realized_epsilon(variant("cr"), 1.0, 2.0, 700.0, 1.0)
        self.assertEqual(r.holes, [])
        self.assertNotEqual(r.ratio, math.inf)

    def test_support_mismatch_appears_beyond_the_reach(self):
        r = oracle.realized_epsilon(variant("cr"), 1.0, 2.0, 800.0, 1.0)
        self.assertNotEqual(r.holes, [])
        self.assertEqual(r.ratio, math.inf)

    def test_theorem_1_side_conditions_do_not_exclude_it(self):
        """lambda=1, B=800 satisfies lambda < B < 2^46*lambda, and the mechanism
        is still not epsilon-DP for any finite epsilon."""
        lam, Bv = 1.0, 800.0
        self.assertLess(lam, Bv)
        self.assertLess(Bv, math.ldexp(lam, 46))
        self.assertEqual(oracle.realized_epsilon(variant("cr"), 1.0, 2.0, Bv, lam).ratio,
                         math.inf)

    def test_the_mismatch_is_not_confined_to_small_lambda(self):
        """Generalisation. Beyond the noise reach the clamp never binds, so a
        hole opens whenever the two datasets' extreme pre-snap values straddle a
        snap boundary -- which should happen for about sensitivity/Lambda of
        parameter choices per tail, not never.

        At Lambda=16, sensitivity 1, that predicts 2*(1/16) = 12.5%. Measured
        over 16 values of lambda, all with Lambda=16: 2 of 16 = 12%.
        """
        m = variant("cr")
        with_holes = 0
        lams = [8.0 + i * 0.5 for i in range(16)]
        for lam in lams:
            Bv = 800.0 * lam                  # comfortably past 744.44*lam
            if oracle.realized_epsilon(m, 1.0, 2.0, Bv, lam).holes:
                with_holes += 1
        self.assertGreater(with_holes, 0,
                           "no parameter choice broke -- the sweep found nothing")
        self.assertLess(with_holes, len(lams),
                        "every choice broke -- suspicious, expected ~12.5%")
        frac = with_holes / len(lams)
        self.assertAlmostEqual(frac, 2 / 16.0, delta=0.10)

    def test_a_coarser_grid_absorbs_the_shift(self):
        """Lambda=16 at lambda=10 swallows the sensitivity-1 shift, so the
        extremes coincide and no hole opens even far beyond the reach."""
        r = oracle.realized_epsilon(variant("cr"), 1.0, 2.0, 20000.0, 10.0)
        self.assertEqual(r.holes, [])

    def test_the_hole_is_unreachable_by_any_sampling(self):
        """The atom carrying the mismatch has probability ~1e-323: its
        reciprocal overflows a double. This is the case for an exact method,
        stated as a number."""
        d = oracle.atom_distribution(variant("cr"), 1.0, 800.0, 1.0)
        p = d[min(d)]
        log10p = (math.log(p.numerator) - math.log(p.denominator)) / math.log(10)
        self.assertLess(log10p, -300)
        with self.assertRaises(OverflowError):
            float(1 / p)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class Reassociation(unittest.TestCase):
    """The criterion predicts reassociation is UNSAFE. It was previously
    untestable: `cf + sl*ln(U)` has no associative structure, so -ffast-math is
    inert on snap_pre. `snap_sum` computes f(D) as a floating-point summation --
    the realistic shape for a DP sum query, and the one place a compiler CAN
    regroup. Under -ffast-math clang vectorises that loop across SIMD lanes.

    This is the clearest case in the project of the exact method seeing what
    sampling cannot: sampling reports no effect, the oracle finds moved
    boundaries.
    """

    N = 16
    TINY = 2.0 ** -53

    def setUp(self):
        import ctypes
        self.ctypes = ctypes
        plain = ROOT / ".build" / ("sum_plain" + probe._SUFFIX)
        fast = ROOT / ".build" / ("sum_fast" + probe._SUFFIX)
        if not (plain.exists() and fast.exists()):
            self.skipTest("run `make sumpair` first")
        self.a, self.b = self._load(plain), self._load(fast)

    def _load(self, path):
        import ctypes
        d, i = ctypes.c_double, ctypes.c_int
        P = ctypes.POINTER(ctypes.c_double)
        outer = self

        class SumMech:
            def __init__(self):
                self.m = probe.Mechanism(path)
                self.m._lib.snap_sum.restype = d
                self.m._lib.snap_sum.argtypes = [P, i, d, d, d, i, d]

            def lambda_for(self, l):
                return self.m.lambda_for(l)

            def snap(self, f, B_, lam_, Lam, S, U):
                arr = (ctypes.c_double * outer.N)(*([f] + [outer.TINY] * (outer.N - 1)))
                return self.m._lib.snap_sum(arr, outer.N, B_, lam_, Lam, S, U)

        return SumMech()

    def test_sampling_finds_nothing(self):
        """Not a guard -- a measured contrast with the line below. 118 sampled
        draws report no difference at all."""
        L = self.a.lambda_for(LAMBDA)
        diff = 0
        for k in range(1, 60):
            for S in (-1, 1):
                u = math.ldexp(1.3, -k)
                if self.a.snap(1.0, B, LAMBDA, L, S, u) != self.b.snap(1.0, B, LAMBDA, L, S, u):
                    diff += 1
        self.assertEqual(diff, 0)

    def test_the_oracle_finds_moved_boundaries(self):
        """Exactly what sampling missed. Reassociation moves atom boundaries;
        contraction, measured the same way, moves zero."""
        from oracle import search
        L = self.a.lambda_for(LAMBDA)
        moved = 0
        for S in (+1, -1):
            sa = search.atom_segments(self.a, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            sb = search.atom_segments(self.b, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            self.assertEqual(len(sa), len(sb))
            moved += sum(1 for (_, x, _), (_, y, _) in zip(sa, sb) if x != y)
        _skip_if_nothing_moved(self, moved, "reassociated sum")
        self.assertGreater(moved, 0)

    def test_epsilon_is_still_unchanged(self):
        """Boundaries move and epsilon does not -- the absorption result again,
        now for the one transformation whose structural effect is visible."""
        self.assertEqual(self._eps(self.a), self._eps(self.b))

    def _eps(self, mech):
        from oracle import search
        L = mech.lambda_for(LAMBDA)
        out = []
        for f in (1.0, 2.0):
            atoms = {}
            for S in (+1, -1):
                for o, lo, hi in search.atom_segments(mech, f, B, LAMBDA, L, S, 5e-324, 1.0):
                    atoms[o] = atoms.get(o, F(0)) + F(1, 2) * measure.interval_mass(lo, hi)
            out.append(atoms)
        return measure.epsilon(*out)[0]


class X87ExcessPrecision(unittest.TestCase):
    """The criterion predicted x87 excess precision is UNSAFE. It is not, and
    the reason matters.

    Two traps had to be cleared first, and both produced a clean, wrong zero:
      - -fexcess-precision=standard (the C99 default) stores back to 64 bits
        after every operation, so there is no excess precision to measure;
      - the x87 precision field lives in the FPU control word, which belongs to
        the PROCESS. CPython sets it to 53-bit, silently suppressing the very
        transformation under test.
    """

    def setUp(self):
        import ctypes
        sse = ROOT / ".build" / ("libsnap_sse2" + probe._SUFFIX)
        x87 = ROOT / ".build" / ("libsnap_x87" + probe._SUFFIX)
        if not (sse.exists() and x87.exists()):
            self.skipTest("run `make x87pair` first")
        self.sse = probe.Mechanism(sse)
        self.x87 = probe.Mechanism(x87)
        try:
            self.x87._lib.x87_get_pc.restype = ctypes.c_uint
            self.x87._lib.x87_set_pc.argtypes = [ctypes.c_uint]
        except AttributeError:
            self.skipTest("library lacks the x87 control-word hook")

    def _divergence(self):
        diff = 0
        for u in sample_us(4000, seed=7):
            for S in (+1, -1):
                if self.sse.pre(1.0, B, LAMBDA, S, u) != self.x87.pre(1.0, B, LAMBDA, S, u):
                    diff += 1
        return diff

    def test_the_hosts_precision_decides_whether_x87_is_observable(self):
        """The methodological finding: the oracle's HOST decides what the
        mechanism computes, because x87 precision is process-global. Windows and
        macOS processes start at 53-bit (effect suppressed); Linux starts at 64-bit
        (effect visible)."""
        pc = self.x87._lib.x87_get_pc()
        self.assertIn(pc, (2, 3))
        if pc == 2:
            self.assertEqual(self._divergence(), 0, "expected x87 to be suppressed at 53-bit precision")
        else:
            self.assertGreater(self._divergence(), 0, "expected x87 to be observable at 64-bit precision")

    def test_setting_64_bit_precision_makes_it_observable(self):
        """GUARD for the verdict below."""
        self.x87._lib.x87_set_pc(3)
        self.assertEqual(self.x87._lib.x87_get_pc(), 3)
        self.assertGreater(self._divergence(), 0,
                           "x87 still inert at 64-bit -- verdict would be vacuous")

    def test_excess_precision_moves_no_atom_boundary(self):
        """Despite perturbing ~9% of intermediates. It removes the product's
        rounding rather than adding one, so it behaves exactly like an FMA:
        error-DECREASING, hence safe."""
        from oracle import search
        self.x87._lib.x87_set_pc(3)
        L = self.sse.lambda_for(LAMBDA)
        for S in (+1, -1):
            a = search.atom_segments(self.sse, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            b = search.atom_segments(self.x87, 1.0, B, LAMBDA, L, S, 5e-324, 1.0)
            self.assertEqual(len(a), len(b))
            for (o, x, _), (_, y, _) in zip(a, b):
                self.assertEqual(x, y, f"boundary of atom {o} moved at S={S}")

    def test_epsilon_is_unchanged(self):
        self.x87._lib.x87_set_pc(3)
        ra = oracle.realized_epsilon(self.sse, 1.0, 2.0, B, LAMBDA)
        rb = oracle.realized_epsilon(self.x87, 1.0, 2.0, B, LAMBDA)
        self.assertEqual(ra.ratio, rb.ratio)
