"""dp-fp-check -- flag configurations and builds that void an ε-DP proof.

Two independent checks, because this project found two independent classes of
defect, and they are not equally dangerous:

  check_parameters  does the mechanism's CONFIGURATION void the guarantee?
                    B beyond the noise reach => support mismatch => epsilon = inf
  check_build_asm   does the compiled artifact apply an error-INCREASING
                    transformation to the privacy-critical arithmetic?

The parameter check comes first and outranks the build check. That ordering is
the project's main lesson: it set out hunting compiler defects and found that
the mechanism's own parameter space was the more dangerous place. No compiler
flag produces an infinite epsilon; a pair of ordinary constructor arguments
does.

The build check deliberately does NOT demand `-ffp-contract=off`. Contraction
removes a rounding, lands inside Mironov's envelope, and was measured not to
move a single atom boundary (docs/21-oracle.md). Flagging it would be cargo
cult -- and a checker that flags safe things gets switched off.
"""
import math
import re
from collections import namedtuple

from . import support

Finding = namedtuple("Finding", "code fatal detail")

#: |ln(smallest positive double)| = 744.44. The noise is lambda*LN(U*) and U*
#: cannot be below 2^-1074, so the noise can never reach past lambda times this.
NOISE_REACH = -support.LN_FLOOR

#: Fused multiply-add mnemonics across x86-64 and arm64.
_FUSED = re.compile(r"\b(v?fn?m(?:add|sub)[a-z0-9]*)\b", re.I)

#: x87 stack ops, including the popping and reversed forms (faddp, fsubrp, fdivrp). Word-anchored so
#: `vfmadd132sd` and `vaddsd` do not match; the lookahead skips arm64 float ops (`fmul d0, d1, d2`,
#: `fadd v0.2d, ...`), which share mnemonics but take d/s/h scalar or v/q vector registers.
_X87 = re.compile(
    r"\bf(?:ld|st|stp|mul|add|sub|subr|div|divr|ild|istp?)[lsqt]?p?\b(?!\s+[dshvq]\d)", re.I)

_UNSAFE_FLAGS = {
    "-ffast-math": ("FAST_MATH", "reassociation and finite-math assumptions"),
    "-Ofast": ("FAST_MATH", "implies -ffast-math"),
    "-funsafe-math-optimizations": ("FAST_MATH", "permits reassociation"),
    "-mfpmath=387": ("X87_EXCESS_PRECISION", "x87 evaluates at 80-bit and spills at 64"),
}


def check_parameters(epsilon, sensitivity, lower, upper):
    """Findings about the mechanism's configuration alone -- no build involved.

    `lower`/`upper` are the data bounds; `B` is the symmetric bound after
    scaling to sensitivity 1, matching diffprivlib's `_scale_bound`.
    """
    for name, v in (("epsilon", epsilon), ("sensitivity", sensitivity), ("lower", lower), ("upper", upper)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError("%s must be a finite number, got %r" % (name, v))
    if not epsilon > 0 or not sensitivity > 0:
        raise ValueError("epsilon must be positive and sensitivity must be positive")
    if not lower < upper:
        raise ValueError("lower must be less than upper")
    findings = []
    lam = 1.0 / epsilon
    B = (upper - lower) / (2.0 * sensitivity)
    reach = lam * NOISE_REACH

    if not lam < B:
        findings.append(Finding(
            "LAMBDA_GE_B", True,
            "Theorem 1 requires lambda < B; got lambda=%g, B=%g" % (lam, B)))

    # The exact condition (docs/74): the outer clamp must bind at the extreme atom for EVERY value
    # f(D) in [-B, B], including f(D) = -B, where the noise has the most room left before the clamp.
    # That needs about B < R/2, half the reach, not B < R.
    Lam = support.lattice(lam)
    if lam < B and not support.finite_everywhere(B, lam, Lam):
        bmax = support.max_safe_B(lam, Lam)
        findings.append(Finding(
            "SUPPORT_MISMATCH", True,
            "B=%g is beyond what the clamp can hold: the noise reach is lambda*744.44=%g, and for a dataset "
            "with f(D) near -B the extreme output atom is fixed by the noise, not the clamp, so it shifts "
            "with f(D). An output reachable under one dataset is then impossible under its neighbour: "
            "epsilon is INFINITE. Theorem 1's stated conditions (lambda < B < 2^46*lambda) do not exclude "
            "this. The exact condition is reach - B > Lambda*(ceil(B/Lambda) - 1/2), here B <= %g "
            "(%.1f * lambda), about half the reach. Reduce B, or clamp the noise to B (docs/74)."
            % (B, reach, bmax, bmax / lam)))

    return findings


def check_build_asm(asm):
    """Findings about emitted assembly for a privacy-critical region."""
    findings = []
    if _X87.search(asm):
        findings.append(Finding(
            "X87_EXCESS_PRECISION", True,
            "x87 stack arithmetic keeps intermediates at 80-bit precision. Where that rounds ONE result twice "
            "(80 bits, then 64 on a spill) it is a double rounding, which can increase error; where it removes "
            "an intermediate rounding from a multi-operation expression, as in snap_pre, it was measured safe "
            "(docs/30-criterion-validation.md). Assembly alone cannot tell the two apart, so this stays fatal "
            "until the region is checked."))
    if _FUSED.search(asm):
        findings.append(Finding(
            "CONTRACTION", False,
            "fused multiply-add present. This is SAFE: it removes a rounding, "
            "landing inside Mironov's (1+eta)^2 envelope. Measured to move 0 of "
            "16 atom boundaries. Reported for the record, not as a defect."))
    return findings


def check_flags(flags):
    """Findings about the compiler flags a build was made with."""
    findings = []
    seen = set()
    for flag in flags:
        hit = _UNSAFE_FLAGS.get(flag)
        if hit and hit[0] not in seen:
            code, why = hit
            seen.add(code)
            findings.append(Finding(
                code, True,
                "%s: %s. This permits error-INCREASING rewrites of the "
                "privacy-critical arithmetic." % (flag, why)))
    return findings


def check_source(src):
    """Findings about the source text itself."""
    findings = []
    if "#pragma STDC FP_CONTRACT" in src:
        findings.append(Finding(
            "PRAGMA_IGNORED", False,
            "GCC 16.2.0 ignores '#pragma STDC FP_CONTRACT' outright "
            "(-Wunknown-pragmas), so contraction cannot be scoped to a region "
            "in source. Control it per translation unit with a flag instead. "
            "Note contraction is safe anyway -- this matters only if you were "
            "relying on the pragma for something else."))
    return findings
