"""Phase 5: the checker.

Two independent checks, because the project found two independent classes of
defect:

  parameters -- does the mechanism's configuration void the guarantee outright?
                (B beyond half the noise reach => support mismatch => epsilon = inf; docs/74)
  build      -- does the compiled artifact apply an error-INCREASING
                transformation to a privacy-critical region?

The parameter check is the one that catches a real epsilon = infinity, so it
runs first and its findings outrank anything the build check reports.
"""
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from oracle import check  # noqa: E402


class ParameterCheck(unittest.TestCase):
    def test_accepts_a_sound_configuration(self):
        f = check.check_parameters(epsilon=0.1, sensitivity=1.0, lower=-100, upper=100)
        self.assertEqual([x.code for x in f], [])

    def test_flags_bounds_beyond_the_noise_reach(self):
        """Snapping(epsilon=1.0, bounds=[-800,800]) -- diffprivlib accepts this
        and the mechanism is not epsilon-DP for any finite epsilon."""
        f = check.check_parameters(epsilon=1.0, sensitivity=1.0, lower=-800, upper=800)
        self.assertIn("SUPPORT_MISMATCH", [x.code for x in f])

    def test_does_not_flag_inside_half_the_reach(self):
        for half_width in (350, 372):
            f = check.check_parameters(epsilon=1.0, sensitivity=1.0, lower=-half_width, upper=half_width)
            self.assertNotIn("SUPPORT_MISMATCH", [x.code for x in f], half_width)

    def test_flags_between_half_the_reach_and_the_reach(self):
        """The earlier ceiling was the full reach (744 lambda). Datasets with f(D) near -B break it at about
        half that: B = 373 and 700 at lambda = 1 both have a pair with different supports (docs/74)."""
        for half_width in (373, 400, 700):
            f = check.check_parameters(epsilon=1.0, sensitivity=1.0, lower=-half_width, upper=half_width)
            self.assertIn("SUPPORT_MISMATCH", [x.code for x in f], half_width)

    def test_the_ceiling_scales_with_lambda(self):
        # epsilon 0.5 -> lambda 2, ceiling 744 = 372 * 2
        ok = check.check_parameters(epsilon=0.5, sensitivity=1.0, lower=-744, upper=744)
        bad = check.check_parameters(epsilon=0.5, sensitivity=1.0, lower=-746, upper=746)
        self.assertNotIn("SUPPORT_MISMATCH", [x.code for x in ok])
        self.assertIn("SUPPORT_MISMATCH", [x.code for x in bad])

    def test_flags_the_epsilon_2_case_too(self):
        f = check.check_parameters(epsilon=2.0, sensitivity=1.0, lower=-500, upper=500)
        self.assertIn("SUPPORT_MISMATCH", [x.code for x in f])

    def test_support_mismatch_is_reported_as_fatal(self):
        f = check.check_parameters(epsilon=1.0, sensitivity=1.0, lower=-800, upper=800)
        self.assertTrue(any(x.fatal for x in f if x.code == "SUPPORT_MISMATCH"))

    def test_flags_lambda_at_or_above_B(self):
        """Theorem 1 needs lambda < B."""
        f = check.check_parameters(epsilon=1.0, sensitivity=1.0, lower=-0.5, upper=0.5)
        self.assertIn("LAMBDA_GE_B", [x.code for x in f])

    def test_refuses_what_is_not_a_configuration(self):
        """A zero or negative epsilon or sensitivity, a non-finite value, or an empty range is a usage error,
        not a configuration to judge: before, epsilon=0 raised ZeroDivisionError and NaN produced no finding."""
        nan, inf = float("nan"), float("inf")
        for bad in (dict(epsilon=0), dict(epsilon=-1), dict(epsilon=nan), dict(epsilon=inf), dict(sensitivity=0),
                    dict(sensitivity=-1), dict(sensitivity=nan), dict(lower=nan), dict(upper=inf),
                    dict(lower=100, upper=100), dict(lower=100, upper=-100)):
            args = {**dict(epsilon=0.1, sensitivity=1.0, lower=-100, upper=100), **bad}
            with self.assertRaises(ValueError, msg=str(bad)):
                check.check_parameters(**args)

    def test_the_cli_reports_a_usage_error_not_a_traceback(self):
        cli = Path(__file__).resolve().parents[1] / "tools" / "dp-fp-check"
        r = subprocess.run([sys.executable, str(cli), "--epsilon", "0", "--lower", "-1", "--upper", "1"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("epsilon must be", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_finding_carries_the_numbers_that_justify_it(self):
        f = [x for x in check.check_parameters(epsilon=1.0, sensitivity=1.0,
                                               lower=-800, upper=800)
             if x.code == "SUPPORT_MISMATCH"][0]
        self.assertIn("744", f.detail)
        self.assertIn("800", f.detail)


class BuildCheck(unittest.TestCase):
    """Reads emitted assembly. Contraction is SAFE -- it removes a rounding --
    so a checker that flags every deviation is useless here. Only
    error-increasing transformations are reported."""

    FUSED = "\tvfmadd132sd\t%xmm2, %xmm8, %xmm4\n"
    PLAIN = "\tvmulsd\t%xmm7, %xmm0, %xmm2\n\tvaddsd\t%xmm1, %xmm2, %xmm3\n"

    def test_contraction_is_not_flagged(self):
        f = check.check_build_asm(self.FUSED)
        self.assertEqual([x.code for x in f if x.fatal], [])

    def test_contraction_is_reported_as_informational(self):
        codes = [x.code for x in check.check_build_asm(self.FUSED)]
        self.assertIn("CONTRACTION", codes)

    def test_plain_arithmetic_reports_nothing(self):
        self.assertEqual(check.check_build_asm(self.PLAIN), [])

    def test_x87_excess_precision_is_flagged(self):
        f = check.check_build_asm("\tfldl\t-8(%ebp)\n\tfmull\t-16(%ebp)\n")
        self.assertIn("X87_EXCESS_PRECISION", [x.code for x in f])
        self.assertTrue(any(x.fatal for x in f))

    def test_arm64_scalar_float_is_not_x87(self):
        f = check.check_build_asm("\tfmul\td0, d1, d2\n\tfadd\td0, d0, d3\n")
        self.assertEqual(f, [])

    def test_arm64_vector_float_is_not_x87(self):
        """A vectorised sum on arm64 (snap_sum under -ffast-math) uses fadd/fmul on v registers."""
        f = check.check_build_asm("\tfadd\tv0.2d, v0.2d, v1.2d\n\tfmul\tv2.4s, v3.4s, v4.4s\n\tfadd\tq0, q1, q2\n")
        self.assertEqual(f, [])

    def test_x87_popping_forms_are_flagged(self):
        for op in ("faddp\t%st, %st(1)", "fmulp\t%st, %st(1)", "fsubrp\t%st, %st(1)", "fdivp\t%st, %st(1)"):
            f = check.check_build_asm("\t%s\n" % op)
            self.assertIn("X87_EXCESS_PRECISION", [x.code for x in f], op)

    def test_x87_finding_matches_what_was_measured(self):
        """docs/30: x87 is unsafe where it double-rounds ONE result and safe where it removes an intermediate
        rounding, as in snap_pre. Assembly cannot say which, so it stays fatal, but must not claim the first."""
        d = next(x for x in check.check_build_asm("\tfldl\t8(%esp)\n") if x.code == "X87_EXCESS_PRECISION").detail
        self.assertIn("docs/30", d)
        self.assertNotIn("the unsafe direction", d)

    def test_fast_math_flag_is_flagged(self):
        f = check.check_flags(["-O2", "-ffast-math"])
        self.assertIn("FAST_MATH", [x.code for x in f])
        self.assertTrue(any(x.fatal for x in f))

    def test_contract_off_is_not_required(self):
        """Day 0 and Phase 2 both show contraction is safe, so demanding
        -ffp-contract=off would be cargo cult. The checker must not."""
        self.assertEqual(check.check_flags(["-O2", "-march=x86-64-v3"]), [])

    def test_pragma_cannot_be_relied_on_for_scoping(self):
        """GCC 16.2.0 ignores #pragma STDC FP_CONTRACT outright
        (-Wunknown-pragmas), so a source-scoped opt-out does not exist."""
        f = check.check_source("#pragma STDC FP_CONTRACT OFF\n")
        self.assertIn("PRAGMA_IGNORED", [x.code for x in f])


if __name__ == "__main__":
    unittest.main(verbosity=2)
