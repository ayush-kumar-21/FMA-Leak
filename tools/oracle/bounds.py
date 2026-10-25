"""Theorem 1's bound arithmetic, in exact rationals.

Nothing here touches a compiled artifact -- it is the paper arithmetic that
deployed libraries invert to choose lambda. Keeping it exact matters because the
whole point is a factor of 2^65 hiding inside a formula that looks fine in f64.
"""
from fractions import Fraction as F

from .support import LN_FLOOR

#: Mironov's eta: the LARGEST value with 1 (+) eta == 1, i.e. 2^-53.
#: This is HALF C's DBL_EPSILON (2^-52). Using DBL_EPSILON doubles the
#: correction term and silently overstates epsilon.
ETA_F64 = F(1, 2 ** 53)

#: What smartnoise-core's redefine_epsilon assumes, via compute_precision's
#: `118.max(...)`. Nothing in the executed arithmetic delivers it.
ETA_MPFR118 = F(1, 2 ** 118)


def redefine_epsilon(eps, b, eta):
    """smartnoise validator-rust/src/components/snapping_mechanism.rs:

        (epsilon - 2.0 * eta) / (1.0 + 12.0 * b * eta)

    Inverts Theorem 1's bound so a caller can pick lambda = 1/result from a
    requested epsilon.
    """
    eps, b, eta = F(eps), F(b), F(eta)
    return (eps - 2 * eta) / (1 + 12 * b * eta)


def theorem1_bound(lam, b, eta):
    """The epsilon a given build's arithmetic can support:

        1/lambda + 12*B*eta/lambda + 2*eta
    """
    lam, b, eta = F(lam), F(b), F(eta)
    return F(1) / lam + 12 * b * eta / lam + 2 * eta


def provable_gap(eps, b_over_lambda):
    """How far the provable epsilon exceeds the reported one, for an f64 build.

    smartnoise picks lambda using eta = 2^-118, where the correction is ~1e-35
    and lambda is effectively 1/epsilon. The add that executes delivers
    eta = 2^-53, so the supportable bound carries `12*(B/lambda)*eta + 2*eta`
    that the reported number does not.

    Note the result does not depend on `eps`: the gap is ADDITIVE. Its severity
    therefore depends entirely on how small the requested epsilon was, which is
    why quoting it as a percentage without naming epsilon is misleading.
    """
    return 12 * F(b_over_lambda) * ETA_F64 + 2 * ETA_F64


def noise_reach(lam):
    """lambda * |ln(smallest positive double)| = lambda * 744.44.

    The noise can never be larger than this, so beyond B = reach the outer clamp
    can never bind. The extreme output atom is then fixed by the noise rather
    than by B -- and it shifts with f(D), which is how a support mismatch opens.
    """
    return lam * -LN_FLOOR
