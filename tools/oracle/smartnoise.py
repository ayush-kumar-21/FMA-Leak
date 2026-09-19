"""A faithful port of smartnoise-core's snapping arithmetic.

Ported rather than linked because the original is Rust and this project has no
Rust toolchain. The port is validated against smartnoise's OWN pinned test
vectors (all 65 of them, from `mod test_get_closest_multiple_of_lambda`) before
any conclusion is drawn from it -- a port nobody checked would be worth nothing.

Sources, fetched from opendp/smartnoise-core @ develop:
  validator-rust/src/components/snapping_mechanism.rs   redefine_epsilon,
                                                        compute_precision
  runtime-rust/src/utilities/mod.rs                     get_closest_multiple_of_lambda
  runtime-rust/src/utilities/noise.rs                   apply_snapping_noise
"""
import struct
from fractions import Fraction as F

#: `compute_precision` returns `118.max(...)`, so eta is at most 2^-118.
MIN_PRECISION = 118


def compute_precision(epsilon):
    """`Ok(118.max(get_smallest_greater_or_eq_power_of_two(epsilon)? + 2) as u32)`"""
    if epsilon <= 0:
        raise ValueError("epsilon must be positive")
    _, exponent, mantissa = decompose(epsilon)
    smallest_pow2 = exponent + (1 if mantissa > 0 else 0)
    return max(MIN_PRECISION, smallest_pow2 + 2)


def redefine_epsilon(epsilon, b, precision):
    """`(epsilon - 2.0 * eta) / (1.0 + 12.0 * b * eta)` with `eta = 2^-precision`.

    The defect is not in this function -- it is that `precision >= 118` while the
    addition that executes (`value += ...`) is a plain f64 add delivering
    `eta = 2^-53`. The epsilon reported is computed against a precision the
    arithmetic never provides.
    """
    eta = F(1, 2 ** precision)
    return (F(epsilon) - 2 * eta) / (1 + 12 * F(b) * eta)


def decompose(x):
    """Rust's `f64::decompose` -> (sign, exponent, mantissa)."""
    bits = struct.unpack("<Q", struct.pack("<d", x))[0]
    sign = -1 if bits >> 63 else 1
    exponent = ((bits >> 52) & 0x7FF) - 1023
    mantissa = bits & ((1 << 52) - 1)
    return sign, exponent, mantissa


def recompose(sign, exponent, mantissa):
    bits = ((1 if sign < 0 else 0) << 63) \
        | (((exponent + 1023) & 0x7FF) << 52) | mantissa
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def get_closest_multiple_of_lambda(x, m):
    """The snap, by bit manipulation. `m` is log2(Lambda).

    Note the rounding decision is made on the DECOMPOSED magnitude, with the
    sign carried separately -- so a tie rounds away from zero, not toward +inf
    as Mironov's step #7 requires. The two agree for positive values and differ
    for negative ones.
    """
    sign, exponent, mantissa = decompose(x)
    exponent -= m

    if exponent >= 52:
        pass                                   # already an integer multiple
    elif exponent == -1:
        exponent, mantissa = 0, 0              # round magnitude to 1
    elif exponent < -1:
        exponent, mantissa = -1023 - m, 0      # round to zero
    else:
        integer_mask = ((1 << exponent) - 1) << (52 - exponent)
        integer_mantissa = mantissa & integer_mask
        if mantissa & (1 << (52 - (exponent + 1))) == 0:
            mantissa = integer_mantissa        # fractional part < 1/2
        elif integer_mantissa == integer_mask:
            exponent, mantissa = exponent + 1, 0
        else:
            mantissa = integer_mantissa + (1 << (52 - exponent))

    exponent += m
    return recompose(sign, exponent, mantissa)


def provable_vs_reported(epsilon, b):
    """(reported, provable) epsilon for an f64 build.

    smartnoise picks lambda from `redefine_epsilon` at eta = 2^-118, where the
    correction is ~1e-35. The add that executes delivers eta = 2^-53, so the
    bound its arithmetic actually supports carries `12*B*eta/lambda + 2*eta`
    that the reported number does not.
    """
    precision = compute_precision(epsilon)
    eps_prime = redefine_epsilon(epsilon, b, precision)
    lam = 1 / eps_prime
    eta53 = F(1, 2 ** 53)
    provable = F(1) / lam + 12 * F(b) * eta53 / lam + 2 * eta53
    return F(epsilon), provable
