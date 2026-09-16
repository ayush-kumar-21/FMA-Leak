#include "snapping.h"
#include <math.h>
#include <mpfr.h>

/* 2^52: at or above this every double is already an integer. */
#define TWO_52 4503599627370496.0

double snap_round(double x, double Lambda){
    /* Exact: Lambda is a power of two, so this is a pure exponent adjustment. */
    double q = x / Lambda;
    /* Negated compare so NaN takes this branch and propagates. */
    if (!(fabs(q) < TWO_52)) return Lambda * q;
    double fl   = floor(q);
    double frac = q - fl;                        /* exact for |q| < 2^52 */
    double n    = (frac >= 0.5) ? fl + 1.0 : fl; /* frac == 0.5 is the tie: goes up */
    return Lambda * n;
}

double ustar_assemble(int k, uint64_t significand52){
    /* (1 + m/2^52) is exactly representable -- it IS a double with exponent 0
       and significand m -- and ldexp by -k is a pure exponent shift.  So the
       whole assembly is exact for k <= 1022, and degrades into the subnormals
       exactly as the spec requires beyond it. */
    return ldexp(1.0 + (double)significand52 * 0x1p-52, -k);
}

double ln_cr(double x){
    /* Ziv's strategy. Compute ln at precision p, then ask MPFR whether the
       result is provably far enough from a 53-bit rounding boundary that
       rounding it down to double is unambiguous. If not, double p and retry.

       The can_round check is the whole point. `mpfr_log` at a fixed 118 bits
       followed by `to_f64` is a DOUBLE ROUNDING -- p bits, then 53 -- which is
       precisely what spec step #4 forbids and what smartnoise-core ships. One
       rounding, or the assumption does not hold. */
    mpfr_t t;
    mpfr_init2(t, 120);
    for (mpfr_prec_t p = 120; ; p *= 2) {
        mpfr_set_prec(t, p);
        mpfr_set_d(t, x, MPFR_RNDN);   /* exact: p >= 53 */
        mpfr_log(t, t, MPFR_RNDN);     /* error <= 0.5 ulp at precision p */
        if (mpfr_can_round(t, (mpfr_exp_t)(p - 1), MPFR_RNDN, MPFR_RNDN, 53)) break;
        if (p > (mpfr_prec_t)1 << 16) break;   /* unreachable in practice */
    }
    double r = mpfr_get_d(t, MPFR_RNDN);
    mpfr_clear(t);
    return r;
}

double snap_lambda_for(double lambda){
    int e;
    /* frexp is exact: lambda = m * 2^e with m in [0.5, 1).  m == 0.5 exactly
       iff lambda is already a power of two, in which case Lambda IS lambda --
       getting this wrong would return 2*lambda and break the side condition
       1 <= Lambda/lambda < 2 on precisely the inputs most likely to be used. */
    double m = frexp(lambda, &e);
    return (m == 0.5) ? lambda : ldexp(1.0, e);
}

/* Spec assumption #6: the inner clamp is exact, and stable --
   |x-y| <= 1 implies |clamp x - clamp y| <= 1. Assumption #8 reuses it as pure
   post-processing on the outer side. */
static double clamp_b(double x, double B){
    return x < -B ? -B : (x > B ? B : x);
}

double snap_pre(double f, double B, double lambda, int S, double U){
    double cf = clamp_b(f, B);        /* #6 exact */
    double sl = (double)S * lambda;   /* #3 exact: a sign-bit flip */
    /* #2 correctly-rounded LN, #4 ONE correctly-rounded multiply,
       #5 ONE correctly-rounded add. The proof rounds #4 and #5 separately; a
       contracting compiler may fuse them, which removes a rounding and so lands
       strictly inside the (1+eta)^2 envelope (docs/12-refutation-and-pivot.md). */
    return cf + sl * ln_cr(U);
}

double snap_mechanism(double f, double B, double lambda, double Lambda, int S, double U){
    /* #7 exact snap with ties to +inf, then #8 outer clamp. */
    return clamp_b(snap_round(snap_pre(f, B, lambda, S, U), Lambda), B);
}

void snap_rng_seed(snap_rng *r, uint64_t seed){
    /* xorshift64 is stuck at zero, so a zero seed gets the golden-ratio
       constant instead of silently producing a constant stream. */
    r->s = seed ? seed : 0x9E3779B97F4A7C15ULL;
}

static uint64_t rng_next(snap_rng *r){
    uint64_t x = r->s;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    return r->s = x;
}

double ustar_draw(snap_rng *r){
    /* Exponent ~ Geom(1/2): k is 1 plus the number of trailing zero bits in a
       fair stream, so Pr[k] = 2^-k.  Refilling on an all-zero word rather than
       capping at 64 keeps the tail honest -- Covington truncates at 1023 steps,
       which is a real (if tiny) deviation from the spec's draw and belongs in
       the ledger, not hidden in the sampler. */
    int k = 1;
    for (;;) {
        uint64_t w = rng_next(r);
        if (w) { k += __builtin_ctzll(w); break; }
        k += 64;
        if (k > 1074) break;
    }
    /* Below 2^-1074 every double is zero, and U* must stay strictly positive. */
    if (k > 1074) k = 1074;
    return ustar_assemble(k, rng_next(r) >> 12);   /* 52-bit significand */
}

unsigned snap_check_params(double B, double lambda){
    /* Mironov's eta is the LARGEST value with 1 (+) eta == 1, which is 2^-53 --
       half the usual C DBL_EPSILON (2^-52). Using DBL_EPSILON here would double
       the correction term and silently overstate epsilon. */
    const double eta = 0x1p-53;
    unsigned err = 0u;
    if (!(lambda > 0.0) || !isfinite(lambda) || !isfinite(B))
        err |= SNAP_ERR_LAMBDA_RANGE;
    if (!(lambda < B))               err |= SNAP_ERR_LAMBDA_GE_B;
    if (!(B < ldexp(lambda, 46)))    err |= SNAP_ERR_B_TOO_LARGE;
    /* Kept as a separate flag because docs/10-spec.md states it separately, but
       with eta = 2^-53 this is algebraically the same bound as the one above:
       B*eta/lambda < 2^-7  <=>  B < lambda * 2^46.  The unit test asserts the
       equivalence rather than leaving it to the reader. */
    if (!(B * eta / lambda < 0x1p-7)) err |= SNAP_ERR_ETA_RATIO;
    return err;
}
