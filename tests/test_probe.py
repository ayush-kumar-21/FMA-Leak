"""Phase 2 oracle: the bridge to the compiled artifact.

These tests call the SHARED LIBRARY, not a Python model of it. That is the whole
design: reimplementing the arithmetic in Python would let the model drift from
the binary, which is precisely the defect this project reports in
smartnoise-core. See docs/20-oracle-design.md.
"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from oracle import probe  # noqa: E402

B, LAMBDA = 100.0, 10.0


def python_snap_round(x, L):
    """An independent reimplementation of spec step #7, used only to cross-check
    that the library composes pre -> snap -> clamp the way it claims. Safe to
    reimplement because it is exact integer/exponent logic with no libm in it."""
    q = x / L
    if not (abs(q) < 2.0 ** 52):
        return L * q
    fl = math.floor(q)
    frac = q - fl
    return L * (fl + 1.0 if frac >= 0.5 else fl)


def clamp(x, b):
    return -b if x < -b else (b if x > b else x)


class LoadsTheLibrary(unittest.TestCase):
    def setUp(self):
        self.m = probe.Mechanism.load()

    def test_exposes_the_mechanism_entry_points(self):
        self.assertIsInstance(self.m.pre(1.0, B, LAMBDA, 1, 0.5), float)
        self.assertIsInstance(self.m.snap(1.0, B, LAMBDA, 16.0, 1, 0.5), float)
        self.assertEqual(self.m.lambda_for(10.0), 16.0)

    def test_missing_library_raises_a_clear_error(self):
        with self.assertRaises(FileNotFoundError):
            probe.Mechanism(ROOT / ".build" / "definitely-not-here.so")


class Monotonicity(unittest.TestCase):
    """Bisection is only valid if U* -> pre is monotone. docs/20-oracle-design.md
    makes this a stated precondition, asserted per build rather than trusted: a
    break would mean a transformation destroyed the structure Mironov's proof
    relies on, which is a finding in its own right."""

    def setUp(self):
        self.m = probe.Mechanism.load()
        self.us = [math.ldexp(1.0 + i / 64.0, -k)
                   for k in range(1, 20) for i in range(64)]
        self.us = sorted(u for u in self.us if 0.0 < u < 1.0)

    def test_pre_increases_with_u_when_sign_is_positive(self):
        vals = [self.m.pre(1.0, B, LAMBDA, +1, u) for u in self.us]
        ok, witness = probe.is_monotone(vals, increasing=True)
        self.assertTrue(ok, f"monotonicity broke at {witness}")

    def test_pre_decreases_with_u_when_sign_is_negative(self):
        vals = [self.m.pre(1.0, B, LAMBDA, -1, u) for u in self.us]
        ok, witness = probe.is_monotone(vals, increasing=False)
        self.assertTrue(ok, f"monotonicity broke at {witness}")

    def test_is_monotone_actually_detects_a_break(self):
        """If this passes vacuously the precondition check is worthless."""
        ok, witness = probe.is_monotone([1.0, 2.0, 1.5, 3.0], increasing=True)
        self.assertFalse(ok)
        self.assertEqual(witness, (1, 2.0, 1.5))


class CompositionMatchesTheSpec(unittest.TestCase):
    def setUp(self):
        self.m = probe.Mechanism.load()

    def test_snap_is_clamp_of_round_of_pre(self):
        L = self.m.lambda_for(LAMBDA)
        mismatches = 0
        for k in range(1, 20):
            u = math.ldexp(1.3, -k)
            for S in (-1, 1):
                got = self.m.snap(1.0, B, LAMBDA, L, S, u)
                want = clamp(python_snap_round(self.m.pre(1.0, B, LAMBDA, S, u), L), B)
                if got != want:
                    mismatches += 1
        self.assertEqual(mismatches, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
