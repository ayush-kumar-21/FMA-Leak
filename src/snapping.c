#include "snapping.h"
#include "dp_bound.h"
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

/* LN_MODE selects which log the build actually delivers. 0 is the spec's
   correctly-rounded LN; 1 and 2 reproduce defects found in shipping DP
   libraries, so Phase 3 can oracle them from this same source with nothing but
   a -D. The function keeps the name ln_cr in every mode deliberately: that a
   call site says "correctly rounded" tells you nothing about what links. */
#ifndef LN_MODE
#define LN_MODE 0
#endif

double ln_cr(double x){
#if LN_MODE == 2
    /* diffprivlib with crlibm absent:
           try:    from crlibm import log_rn
           except ModuleNotFoundError: log_rn = np.log
       Not correctly rounded, so assumption #2's (1+eta) bound does not hold --
       and it carries no monotonicity guarantee either, which the oracle's
       bisection depends on separately. */
    return log(x);

#elif LN_MODE == 1
    /* smartnoise-core: MPFR at >= 118 bits, then .to_f64().
           value += (to_rug!(sign * lambda) * u_star_sample.ln()).to_f64();
       Two roundings where the proof allows one (spec step #4). Structurally a
       violation regardless of how small the resulting error turns out to be. */
    mpfr_t t;
    mpfr_init2(t, 118);
    mpfr_set_d(t, x, MPFR_RNDN);
    mpfr_log(t, t, MPFR_RNDN);              /* rounding 1: to 118 bits */
    double r = mpfr_get_d(t, MPFR_RNDN);    /* rounding 2: to 53 bits  */
    mpfr_clear(t);
    return r;

#else
    /* Ziv's strategy. Compute ln at precision p, then ask MPFR whether the
       result is provably far enough from a 53-bit rounding boundary that
       rounding it down to double is unambiguous. If not, double p and retry.

       The can_round check is the whole point, and is exactly what LN_MODE 1
       omits: one rounding, or the assumption does not hold. */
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
#endif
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
    /* The pass counts 3 roundings: #3 (an exact multiply by S = +-1, which it cannot know), #4 and #5. */
    return DP_BOUND_OPS(cf + sl * ln_cr(U), 3);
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

double snap_sum(const double *x, int n, double B, double lambda,
                double Lambda, int S, double U){
    /* Left to right, as written. This loop is the ONLY associative structure in
       the whole mechanism, and therefore the only thing a compiler can
       reassociate: `cf + sl*ln(U)` offers nothing to regroup, which is why
       -ffast-math is inert on snap_pre. Here it vectorises the accumulation
       across SIMD lanes, which is a different summation order and a different
       result. The proof models f(D) as a real number and says nothing about how
       it was computed, so no assumption covers this. */
    double f = 0.0;
    for (int i = 0; i < n; i++) f += x[i];
    return snap_mechanism(DP_BOUND(f), B, lambda, Lambda, S, U);
}

/* ---- ZivSnap -------------------------------------------------------------- */

/* Test hooks. Perturb the fast path by whole ulps so the experiments can stand
   in for ANY libm or compiler transformation inside the envelope, on any host:
   a build that fuses, reassociates or double-rounds differs from the reference
   by at most this much, so injecting it at the envelope's edge covers them all.
   Both are 0 in a normal build and the loops compile away. */
#ifndef SNAP_INJECT_LOG_ULPS
#define SNAP_INJECT_LOG_ULPS 0
#endif
#ifndef SNAP_INJECT_Y_ULPS
#define SNAP_INJECT_Y_ULPS 0
#endif

static double nudge(double v, int ulps){
    double dir = ulps > 0 ? INFINITY : -INFINITY;
    for (int i = 0; i < (ulps < 0 ? -ulps : ulps); i++) v = nextafter(v, dir);
    return v;
}

static double ln_fast(double U){ return nudge(log(U), SNAP_INJECT_LOG_ULPS); }

/* Envelope, relative to |cf| + |sl*ln U|. log within 8 ulp (<= 2^-49 relative),
   the multiply and the add within 1 ulp each (2^-53 relative, or 2^-52 for a
   result just under a power of two). The sum of those is < 2^-48; 2^-47 leaves
   a factor of two of headroom for the arithmetic in err and y-err itself. */
#define SNAP_ENV 0x1p-47

/* Decide k = floor(w/Lambda + 1/2), w = c_frac + sl*ln U, exactly.

   One correctly rounded log at precision p, then a rigorous bound on how far the
   computed w can be from the true one. mpfr_log is within half an ulp, and
   ulp(x) <= 2^(1-p)|x|, so the log is within 2^-p of itself relatively; the
   product and the sum each add at most another 2^-p. Together
       |w_computed - w_true| <= 3.1 * 2^-p * (c_frac + |t|)  <  delta = 2^(2-p) * (c_frac + |t|)
   floor(x/Lambda + 1/2) is monotone, so if both ends of [w-delta, w+delta] floor to
   the same integer that integer is the answer; if not, double p and retry. Start at
   64 bits: the draws that reach here are within ~1e-11 of a tie, so 64 bits almost
   always settles it. Temporaries are reused: the init/clear alone is ~150 ns. */
static double snap_exact(double c_frac, double sl, double Lambda, double U){
    static _Thread_local mpfr_t L, t, w, d, lo, hi;
    static _Thread_local int ready = 0;
    if (!ready) { mpfr_inits2(64, L, t, w, d, lo, hi, (mpfr_ptr)0); ready = 1; }
    double k = 0.0;
    for (mpfr_prec_t p = 64; ; p *= 2) {
        mpfr_set_prec(L, p); mpfr_set_prec(t, p); mpfr_set_prec(w, p);
        mpfr_set_prec(d, 64); mpfr_set_prec(hi, p + 8); mpfr_set_prec(lo, p + 8);
        mpfr_set_d(hi, U, MPFR_RNDN);
        mpfr_log(L, hi, MPFR_RNDN);
        mpfr_mul_d(t, L, sl, MPFR_RNDN);
        mpfr_add_d(w, t, c_frac, MPFR_RNDN);
        mpfr_abs(d, t, MPFR_RNDU); mpfr_add_d(d, d, c_frac, MPFR_RNDU);
        mpfr_mul_2si(d, d, 2 - (long)p, MPFR_RNDU);                   /* delta */
        mpfr_sub(lo, w, d, MPFR_RNDD); mpfr_add(hi, w, d, MPFR_RNDU);
        mpfr_div_d(lo, lo, Lambda, MPFR_RNDD); mpfr_add_d(lo, lo, 0.5, MPFR_RNDD);
        mpfr_div_d(hi, hi, Lambda, MPFR_RNDU); mpfr_add_d(hi, hi, 0.5, MPFR_RNDU);
        mpfr_floor(lo, lo); mpfr_floor(hi, hi);
        if (mpfr_equal_p(lo, hi) || p > ((mpfr_prec_t)1 << 14)) {
            k = mpfr_get_d(hi, MPFR_RNDN);
            break;
        }
    }
    return k;
}

double snap_mechanism_fast(double f, double B, double lambda, double Lambda,
                           int S, double U){
    double cf = clamp_b(f, B), sl = (double)S * lambda;
    double y = nudge(cf + sl * ln_fast(U), SNAP_INJECT_Y_ULPS);
    return clamp_b(snap_round(y, Lambda), B);
}

double snap_mechanism_zs(double f, double B, double lambda, double Lambda,
                         int S, double U, int *exact){
    /* Reduce, exactly. Lambda is a power of two, so cf = Lambda*ci + cr holds with
       no rounding (cf*invL is a pure exponent shift; q0 - ci is exact below 2^52),
       and round(cf + noise) = Lambda*(ci + round((cr + noise)/Lambda)) because ci
       is an integer. Only w = cr + noise is computed in floating point, and
       cr < Lambda, so the error bound -- and with it the probability of the slow
       path -- no longer grows with |f| or B. */
    double cf = clamp_b(f, B);
    double invL = 1.0 / Lambda;                 /* exact */
    double q0 = cf * invL, ci = floor(q0);
    double cr = (q0 - ci) * Lambda;             /* in [0, Lambda), exact */
    double sl = (double)S * lambda, t = sl * ln_fast(U);
    double w   = nudge(cr + t, SNAP_INJECT_Y_ULPS);
    double err = SNAP_ENV * (cr + fabs(t));
    /* One floor decides it: w is certified iff w/Lambda is farther from the tie
       point (a half-integer) than err/Lambda. Ties go up, as snap_round does. */
    double qw = w * invL, fl = floor(qw), fr = qw - fl, k;
    if (fabs(fr - 0.5) > err * invL) {
        if (exact) *exact = 0;
        k = fl + (fr >= 0.5 ? 1.0 : 0.0);
    } else {
        if (exact) *exact = 1;
        k = snap_exact(cr, sl, Lambda, U);
    }
    return clamp_b(Lambda * (ci + k), B);       /* integer * 2^e: exact */
}

double snap_mechanism_exact(double f, double B, double lambda, double Lambda, int S, double U){
    /* The same reduction and the same exact decision, with no certification branch:
       every call takes the MPFR path. For callers that must not have a
       data-dependent branch on f(D). */
    double cf = clamp_b(f, B), invL = 1.0 / Lambda;
    double q0 = cf * invL, ci = floor(q0), cr = (q0 - ci) * Lambda;
    return clamp_b(Lambda * (ci + snap_exact(cr, (double)S * lambda, Lambda, U)), B);
}
