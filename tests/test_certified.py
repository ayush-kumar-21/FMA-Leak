"""ZivSnap: is the certified mechanism compiler-invariant, and equal to the ideal?

Five builds of the same source (`make certified`):
  0    plain -O2 (contracting)          off  -ffp-contract=off
  fm   -ffast-math                      p/m  worst-case error INJECTED at the
                                            envelope's edge: log +/-8 ulp, y +/-1 ulp
The injected builds stand in for any libm or compiler transformation inside the
envelope on any host, including this arm64 one where x87 does not exist.

The reference is Python's `decimal` at 60 digits -- independent of MPFR, so the
exact path is checked against something it does not share code with.
"""
import ctypes
import math
import os
import platform
import shutil
import random
import sys
import time
import unittest
from decimal import Decimal, getcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUFFIX = {"Windows": ".dll", "Darwin": ".dylib"}.get(platform.system(), ".so")
B, LAM, LAMBDA = 800.0, 1.0, 1.0
getcontext().prec = 60


def _enable_dependency_lookup():
    """Windows ctypes ignores PATH: register the MinGW bin dir (MPFR, GMP, libgcc live there)."""
    if platform.system() != "Windows" or not hasattr(os, "add_dll_directory"):
        return
    cc = shutil.which("gcc") or shutil.which("clang")
    for d in (os.environ.get("MINGW_BIN"), cc and os.path.dirname(cc),
              r"C:\msys64\mingw64\bin", r"C:\msys64\ucrt64\bin"):
        if d and os.path.isdir(d):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass


def load(name):
    path = ROOT / ".build" / ("libzs_%s%s" % (name, SUFFIX))
    if not path.exists():
        raise unittest.SkipTest("run `make certified` first")
    _enable_dependency_lookup()
    lib = ctypes.CDLL(str(path))
    d, i = ctypes.c_double, ctypes.c_int
    lib.snap_mechanism_zs.restype = d
    lib.snap_mechanism_zs.argtypes = [d, d, d, d, i, d, ctypes.POINTER(i)]
    lib.snap_mechanism_fast.restype = d
    lib.snap_mechanism_fast.argtypes = [d, d, d, d, i, d]
    lib.snap_mechanism_exact.restype = d
    lib.snap_mechanism_exact.argtypes = [d, d, d, d, i, d]
    lib.snap_mechanism.restype = d
    lib.snap_mechanism.argtypes = [d, d, d, d, i, d]
    return lib


def zs(lib, f, S, U, Bv=B):
    flag = ctypes.c_int(0)
    return lib.snap_mechanism_zs(f, Bv, LAM, LAMBDA, S, U, ctypes.byref(flag)), flag.value


def ideal(f, S, U, Bv=B):
    """round(clamp(f) + S*lambda*ln U) in 60-digit arithmetic, ties up, clamped."""
    B = Bv
    cf = max(-B, min(B, f))
    y = Decimal(cf) + Decimal(S * LAM) * Decimal(U).ln()
    n = ((y / Decimal(LAMBDA)) + Decimal("0.5")).to_integral_value(rounding="ROUND_FLOOR")
    return max(-B, min(B, float(n * Decimal(LAMBDA))))


def boundary_probes():
    """U values straddling places where the ideal output flips: solve
    ln U = (y* - cf)/(S*lambda) for y* a half-integer, then scan U's neighbours.
    The scan is wide enough (+/-1200 ulp) to span the injected 8-ulp log error."""
    out = []
    for f in (0.0, 0.37, 123.456, -55.5):
        for S in (1, -1):
            for n in (-100, -30, -7, -2, -1, 0, 1, 2, 7, 30, 100):
                ystar = n + 0.5
                v = (ystar - f) / (S * LAM)
                if not (v < 0 and abs(ystar) < B - 1):   # U must be in (0,1)
                    continue
                u0 = math.exp(v)
                lo, hi = u0, u0
                near = {u0}
                for _ in range(40):                       # dense near the boundary
                    lo, hi = math.nextafter(lo, 0.0), math.nextafter(hi, 1.0)
                    near |= {lo, hi}
                lo, hi = u0, u0
                for k in range(1, 1201):                  # wide enough for injected error
                    lo, hi = math.nextafter(lo, 0.0), math.nextafter(hi, 1.0)
                    if k % 6 == 0:
                        near |= {lo, hi}
                out += [(f, S, u) for u in near if 0.0 < u < 1.0]
    return out


def random_draws(n, seed=1):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        k = 1
        while r.getrandbits(1) == 0 and k < 1074:
            k += 1
        out.append((0.37 if r.getrandbits(1) else -55.5, 1 if r.getrandbits(1) else -1,
                    math.ldexp(1 + r.getrandbits(52) / 2 ** 52, -k)))
    return out


class ZivSnap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.libs = {n: load(n) for n in ("0", "off", "fm", "p", "m")}
        cls.probes = boundary_probes()
        cls.ref = [ideal(*p) for p in cls.probes]

    def run_all(self, name, probes=None):
        lib = self.libs[name]
        return [zs(lib, *p) for p in (probes or self.probes)]

    def test_equals_the_ideal_mechanism_on_boundary_probes(self):
        got = [o for o, _ in self.run_all("0")]
        bad = [(p, g, r) for p, g, r in zip(self.probes, got, self.ref) if g != r]
        self.assertEqual(bad[:3], [], "%d of %d probes differ from the ideal" % (len(bad), len(got)))

    def test_every_build_gives_identical_output(self):
        base = [o for o, _ in self.run_all("0")]
        for name in ("off", "fm", "p", "m"):
            got = [o for o, _ in self.run_all(name)]
            self.assertEqual(got, base, "build %s differs from the reference build" % name)

    def test_identical_across_builds_on_real_draws(self):
        draws = random_draws(60000)
        base = [o for o, _ in self.run_all("0", draws)]
        for name in ("off", "fm", "p", "m"):
            self.assertEqual([o for o, _ in self.run_all(name, draws)], base)

    def test_guard_the_uncertified_path_does_differ(self):
        """Without this the tests above could pass vacuously: the injected error
        must actually change plain, uncertified output at these probes."""
        f0 = [self.libs["0"].snap_mechanism_fast(f, B, LAM, LAMBDA, S, U) for f, S, U in self.probes]
        for name in ("p", "m"):
            fx = [self.libs[name].snap_mechanism_fast(f, B, LAM, LAMBDA, S, U) for f, S, U in self.probes]
            moved = sum(1 for a, b in zip(f0, fx) if a != b)
            self.assertGreater(moved, 0, "injection %s changed nothing -- test vacuous" % name)
            print("\n  uncertified output moved by build %s: %d / %d probes" % (name, moved, len(f0)),
                  file=sys.stderr)

    def test_the_exact_path_is_taken_at_boundaries_and_almost_never_otherwise(self):
        at_boundary = sum(fl for _, fl in self.run_all("0"))
        self.assertGreater(at_boundary, 0, "slow path never taken -- the fallback is untested")
        rand = sum(fl for _, fl in self.run_all("0", random_draws(100000, seed=2)))
        self.assertLessEqual(rand, 2)
        print("\n  exact path: %d / %d boundary probes, %d / 100000 real draws"
              % (at_boundary, len(self.probes), rand), file=sys.stderr)

    def test_always_exact_mode_gives_the_same_output(self):
        """snap_mechanism_exact skips certification entirely. If it ever disagreed
        with the certified path, one of the two would not be the ideal."""
        for name in ("0", "p", "m"):
            lib = self.libs[name]
            for f, S, U in self.probes + random_draws(20000, seed=6):
                self.assertEqual(lib.snap_mechanism_exact(f, B, LAM, LAMBDA, S, U),
                                 zs(lib, f, S, U)[0])

    def test_speed_against_the_always_exact_reference(self):
        lib = self.libs["0"]
        draws = random_draws(20000, seed=3)
        t = time.perf_counter()
        for f, S, U in draws:
            lib.snap_mechanism_zs(f, B, LAM, LAMBDA, S, U, None)
        zt = time.perf_counter() - t
        t = time.perf_counter()
        for f, S, U in draws:
            lib.snap_mechanism(f, B, LAM, LAMBDA, S, U)       # MPFR ln on every call
        rt = time.perf_counter() - t
        print("\n  20000 calls: ZivSnap %.0f ms, reference mechanism %.0f ms (%.1fx)"
              % (zt * 1e3, rt * 1e3, rt / zt), file=sys.stderr)


BIG = 2.0 ** 45          # near the top of Theorem 1's range (B < 2^46 * lambda)


def big_probes():
    """The regime the exact reduction exists for: |f| ~ 1e13, where an error bound
    proportional to |f| would be ~0.1 and the slow path would fire constantly."""
    out = []
    for f in (2.0 ** 44 + 0.37, 2.0 ** 44 - 123.456, -(2.0 ** 44) + 55.5, 2.0 ** 45 - 7.25):
        for S in (1, -1):
            for n in (-100, -30, -7, -2, -1, 0, 1, 2, 7, 30, 100):
                v = (math.floor(f) + 0.5 + n - f) / (S * LAM)
                if not (v < 0 and abs(v) < 700):
                    continue
                u0 = math.exp(v)
                near, lo, hi = {u0}, u0, u0
                for k in range(1, 1201):
                    lo, hi = math.nextafter(lo, 0.0), math.nextafter(hi, 1.0)
                    if k <= 40 or k % 6 == 0:
                        near |= {lo, hi}
                out += [(f, S, u) for u in near if 0.0 < u < 1.0]
    return out


class ZivSnapLargeValues(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.libs = {n: load(n) for n in ("0", "off", "fm", "p", "m")}
        cls.probes = big_probes()
        cls.ref = [ideal(f, S, U, BIG) for f, S, U in cls.probes]

    def test_equals_the_ideal_at_large_f(self):
        got = [zs(self.libs["0"], f, S, U, BIG)[0] for f, S, U in self.probes]
        bad = [(p, g, r) for p, g, r in zip(self.probes, got, self.ref) if g != r]
        self.assertEqual(bad[:3], [], "%d of %d differ from the ideal" % (len(bad), len(got)))

    def test_identical_across_builds_at_large_f(self):
        base = [zs(self.libs["0"], f, S, U, BIG)[0] for f, S, U in self.probes]
        for name in ("off", "fm", "p", "m"):
            got = [zs(self.libs[name], f, S, U, BIG)[0] for f, S, U in self.probes]
            self.assertEqual(got, base, "build %s differs at large f" % name)

    def test_slow_path_rate_does_not_grow_with_f(self):
        """The point of the reduction. An error bound proportional to |f| would send
        about a quarter of draws here to the slow path."""
        r = random.Random(5)
        n, hits = 100000, 0
        for f, S, U in random_draws(n, seed=4):
            hits += zs(self.libs["0"], r.uniform(-BIG, BIG), S, U, BIG)[1]
        at_boundary = sum(zs(self.libs["0"], f, S, U, BIG)[1] for f, S, U in self.probes)
        self.assertGreater(at_boundary, 0, "slow path never taken at large f -- untested")
        self.assertLessEqual(hits, 2)
        print("\n  large f: slow path %d / %d draws, %d / %d boundary probes"
              % (hits, n, at_boundary, len(self.probes)), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
