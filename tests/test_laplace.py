"""The oracle's second mechanism, diffprivlib's Laplace (docs/73-second-mechanism.md).

Pure-Python tests always run; the C variants need `make laplace`; the real library needs `pip install diffprivlib`."""
import math
import random
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "oracle"))
import laplace as L  # noqa: E402
import laplace_report as R  # noqa: E402


class ReachabilityIsSound(unittest.TestCase):
    """`reachable` must never say "impossible" for an output the arithmetic really produces."""

    def test_every_real_output_is_reachable_unfused(self):
        r = random.Random(1)
        for _ in range(3000):
            v, scale, y = r.choice([0.0, 1.0, -3.5, 0.3]), r.choice([1.0, 10.0, 0.37]), r.gauss(0, 4)
            o = v - scale * y  # two roundings, as written in Python
            self.assertTrue(L.reachable(v, scale, o, False), (v, scale, y, o))

    def test_every_real_output_is_reachable_fused(self):
        r = random.Random(2)
        for _ in range(3000):
            v, scale, y = r.choice([0.0, 1.0, -3.5, 0.3]), r.choice([1.0, 10.0, 0.37]), r.gauss(0, 4)
            o = float(Fraction(v) - Fraction(scale) * Fraction(y))  # one rounding, as an FMA does
            self.assertTrue(L.reachable(v, scale, o, True), (v, scale, y, o))

    def test_a_fine_output_is_impossible_at_one(self):
        # 1 - x is a multiple of 2^-53 for every x in [0.5, 1): nothing finer than that near 0 is reachable.
        for fused in (False, True):
            self.assertFalse(L.reachable(1.0, 1.0, 2.0 ** -60, fused))
            self.assertFalse(L.reachable(1.0, 1.0, 3 * 2.0 ** -60, fused))
            self.assertTrue(L.reachable(1.0, 1.0, 2.0 ** -53, fused))
            self.assertTrue(L.reachable(1.0, 1.0, 0.0, fused))

    def test_negative_control_an_input_always_reaches_its_own_outputs(self):
        us = L.draws(2000, 3)
        for v in (0.0, 1.0):
            outs = [L.output_py(v, 1.0, u) for u in us]
            self.assertEqual(L.unreachable_mass(outs, v, 1.0, False)[0], 0)


class TheMechanism(unittest.TestCase):
    def test_the_port_is_the_source_line(self):
        src = (ROOT / "src" / "laplace.c").read_text(encoding="utf-8")
        self.assertIn(L.SOURCE_LINE, src)  # the library's line, quoted in the file's header
        self.assertIn("LN(1.0 - u1) * COS(LAP_PI * u2) + LN(1.0 - u3) * COS(LAP_PI * u4)", src)  # and its port

    def test_a_third_or_more_of_the_mass_at_zero_is_impossible_at_one(self):
        us = L.draws(4000, 11)
        outs = [L.output_py(0.0, 1.0, u) for u in us]
        k, n, (lo, hi) = L.unreachable_mass(outs, 1.0, 1.0, False)
        self.assertGreater(lo, 0.30, (k, n))

    def test_the_share_falls_with_epsilon_but_stays_positive(self):
        us = L.draws(4000, 12)
        outs = [L.output_py(0.0, 10.0, u) for u in us]
        k, n, (lo, hi) = L.unreachable_mass(outs, 1.0, 10.0, False)
        self.assertGreater(lo, 0.03)
        self.assertLess(hi, 0.15)


class SnappingPreconditionFails(unittest.TestCase):
    def test_a_bucket_is_not_one_contiguous_run(self):
        runs = L.preimage_runs(30000, 1)
        self.assertGreater(runs["median_runs"], 3)
        self.assertLess(runs["single_run_buckets"], runs["buckets"] / 4)


class CompiledVariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.libs = {n: L.load(n) for n in ("libm_off", "libm_on", "cr_off", "cr_on")}
        if not all(cls.libs.values()):
            raise unittest.SkipTest("run `make laplace` first")

    def test_contraction_off_is_the_python_arithmetic(self):
        # Equal up to the platform libm: a Python built against another C runtime (python.org on Windows) differs
        # from the MinGW libm in the last bit or two of log and cos, which is itself the libm finding.
        for u in L.draws(300, 4):
            a, b = self.libs["libm_off"].lap_output(0.0, 1.0, *u), L.output_py(0.0, 1.0, u)
            self.assertLessEqual(abs(a - b), 8 * math.ulp(b), (a, b))

    def test_contraction_changes_the_noise_and_the_defect_survives_it(self):
        us = L.draws(3000, 5)
        off = [self.libs["libm_off"].lap_noise(*u) for u in us]
        on = [self.libs["libm_on"].lap_noise(*u) for u in us]
        self.assertGreater(sum(a != b for a, b in zip(off, on)), 100)  # it perturbs the noise ...
        for name in ("libm_off", "libm_on", "cr_off", "cr_on"):  # ... and the verdict is the same in every build
            outs = [self.libs[name].lap_output(0.0, 1.0, *u) for u in us]
            k, n, (lo, hi) = L.unreachable_mass(outs, 1.0, 1.0, False)
            self.assertGreater(lo, 0.25, name)

    def test_correctly_rounded_log_and_cos_do_not_remove_it(self):
        us = L.draws(2000, 6)
        outs = [self.libs["cr_off"].lap_output(0.0, 1.0, *u) for u in us]
        self.assertGreater(L.unreachable_mass(outs, 1.0, 1.0, False)[2][0], 0.25)


class RealLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = R.real_library()
        if not cls.real:
            raise unittest.SkipTest("diffprivlib not installed")

    def test_the_port_is_bit_identical_to_the_library(self):
        np, _, Laplace = self.real
        uni = np.random.RandomState(9).random_sample(4 * 800).reshape(800, 4)
        mech = Laplace(epsilon=1.0, sensitivity=1.0, random_state=9)
        for u in uni:
            self.assertEqual(mech.randomise(0.0), L.output_py(0.0, 1.0, tuple(float(x) for x in u)))

    def test_the_library_itself_has_the_support_mismatch(self):
        np, _, Laplace = self.real
        mech = Laplace(epsilon=1.0, sensitivity=1.0, random_state=10)
        outs = [mech.randomise(0.0) for _ in range(3000)]
        k, n, (lo, hi) = L.unreachable_mass(outs, 1.0, 1.0, False)
        self.assertGreater(lo, 0.30, (k, n))


if __name__ == "__main__":
    unittest.main()
