"""Phase 4: audit of deployed code, run against an installed release.

Skipped unless diffprivlib is importable, so the suite stays runnable without it.

These tests pin findings about third-party code. They are characterisation tests
by nature -- they were written after measuring, not to drive an implementation --
and they exist so that an upstream fix shows up here as a failure rather than
going unnoticed.
"""
import math
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

try:
    # diffprivlib's package __init__ imports models -> sklearn internals that
    # newer sklearn no longer exposes. The audit needs only mechanisms.snapping.
    sys.modules.setdefault("diffprivlib.models", types.ModuleType("diffprivlib.models"))
    import numpy as np
    from diffprivlib.mechanisms import snapping as sn
    HAVE_DPL = True
except Exception:  # pragma: no cover - environment dependent
    HAVE_DPL = False

SMALLEST = 5e-324


@unittest.skipUnless(HAVE_DPL, "diffprivlib not installed")
class DiffprivlibConstants(unittest.TestCase):
    def test_eta_is_mironovs_not_dbl_epsilon(self):
        """effective_epsilon uses np.finfo(float).epsneg = 2^-53, which IS
        Mironov's eta (the largest value with 1 (+) eta == 1). Half of C's
        DBL_EPSILON. diffprivlib gets this right; smartnoise-core uses 2^-118."""
        self.assertEqual(float(np.finfo(float).epsneg), 2.0 ** -53)
        self.assertEqual(float(np.finfo(float).eps), 2.0 ** -52)

    def test_crlibm_fallback_is_active_on_a_default_install(self):
        """crlibm is not a dependency, so assumption #2 is violated out of the
        box, silently, at import time."""
        try:
            import crlibm  # noqa: F401
            self.skipTest("crlibm is installed; the fallback is not active here")
        except ModuleNotFoundError:
            pass
        self.assertIs(sn.log_rn, np.log)


@unittest.skipUnless(HAVE_DPL, "diffprivlib not installed")
class DiffprivlibSnapIsCorrect(unittest.TestCase):
    """Worth pinning: their `value % lambda_` is a different algorithm from the
    spec's bit manipulation and reaches the same answer, including for
    negatives, because Python's modulo is floored."""

    def setUp(self):
        class Stub(sn.Snapping):
            def __init__(self):
                self.epsilon = 1.0
        self.stub = Stub()

    def snap(self, x, lam):
        return sn.Snapping._round_to_nearest_power_of_2(self.stub, x, lam)

    def test_ties_resolve_toward_positive_infinity(self):
        for x, want in ((8.0, 16.0), (24.0, 32.0), (40.0, 48.0),
                        (-8.0, 0.0), (-24.0, -16.0), (-40.0, -32.0)):
            self.assertEqual(self.snap(x, 16.0), want, f"tie at {x}")

    def test_non_ties_round_to_nearest(self):
        for x, want in ((7.0, 0.0), (9.0, 16.0), (-7.0, 0.0), (-9.0, -16.0)):
            self.assertEqual(self.snap(x, 16.0), want, f"at {x}")


@unittest.skipUnless(HAVE_DPL, "diffprivlib not installed")
class DiffprivlibSupportMismatch(unittest.TestCase):
    """The serious finding. Beyond the noise reach (744.44*lambda) the clamp
    never binds, so the extreme atom is set by the noise and shifts with f(D).
    An output reachable under D and impossible under D' means epsilon = infinity.

    Reproduced through the PUBLIC api, patching only the two RNG entry points.
    """

    @staticmethod
    def extreme(epsilon, lower, upper, f, sign_bit):
        m = sn.Snapping(epsilon=epsilon, sensitivity=1.0, lower=lower, upper=upper)
        m._uniform_sampler = lambda: SMALLEST
        m._getrandbits = lambda bits: sign_bit
        return float(m.randomise(f))

    def test_inside_the_noise_reach_the_supports_match(self):
        for bit in (0, 1):
            self.assertEqual(self.extreme(1.0, -700.0, 700.0, 1.0, bit),
                             self.extreme(1.0, -700.0, 700.0, 2.0, bit))

    def test_epsilon_1_with_wide_bounds_has_a_support_mismatch(self):
        """Snapping(epsilon=1.0, sensitivity=1, lower=-800, upper=800):
        f(D)=1 can output -744; f(D)=2 cannot. epsilon is infinite."""
        self.assertEqual(self.extreme(1.0, -800.0, 800.0, 1.0, 0), -744.0)
        self.assertEqual(self.extreme(1.0, -800.0, 800.0, 2.0, 0), -742.0)

    def test_epsilon_2_mismatches_in_both_tails(self):
        self.assertNotEqual(self.extreme(2.0, -500.0, 500.0, 1.0, 0),
                            self.extreme(2.0, -500.0, 500.0, 2.0, 0))
        self.assertNotEqual(self.extreme(2.0, -500.0, 500.0, 1.0, 1),
                            self.extreme(2.0, -500.0, 500.0, 2.0, 1))

    def test_the_trigger_is_the_noise_reach_not_an_arbitrary_bound(self):
        """744.44 = |ln(2^-1074)|. Below it the clamp binds and supports agree;
        above it they need not."""
        from oracle import bounds
        reach = bounds.noise_reach(1.0)
        self.assertLess(700.0, reach)
        self.assertGreater(800.0, reach)

    def test_the_distinguishing_output_is_unreachable_by_sampling(self):
        """It needs the single smallest positive double out of ~2^62 draws."""
        self.assertEqual(SMALLEST, 5e-324)
        self.assertEqual(math.nextafter(0.0, 1.0), SMALLEST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
