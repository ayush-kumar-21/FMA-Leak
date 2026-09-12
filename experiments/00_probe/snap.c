#include <math.h>
/* Mironov snapping mechanism core (CCS 2012), faithful shape:
   S(f) = clamp_B( round_Lambda( clamp_B(f) + S * lambda * ln(U) ) )   */
static double clampB(double x, double B){ return x < -B ? -B : (x > B ? B : x); }

static double round_to_multiple(double x, double L){
    /* Round to nearest multiple of Lambda.  Exact for L a power of two:
       both the divide and the multiply are pure exponent adjustments.
       PROBE-ONLY DEVIATION: nearbyint() breaks ties to EVEN, but Mironov's
       spec requires ties toward +inf (docs/10-spec.md step #7).  Ties are
       measure-zero under random sampling so this does not affect the day-0
       numbers, but Phase 1's reference implementation must NOT inherit it --
       it needs the exact bit-manipulation snap with ties to +inf. */
    double q = x / L;
    return L * nearbyint(q);
}

/* The pre-snap value.  snap() is defined in terms of THIS function so the
   multiply-add exists in exactly one place -- an earlier version duplicated
   the expression, the two drifted, and the F3 guard silently measured the
   wrong one.  Do not re-inline this by hand. */
double snap_pre(double f, double B, double lambda, int S, double U){
    double cf = clampB(f, B);
    double sl = (double)S * lambda;   /* exact: sign-bit flip */
    return cf + sl * log(U);          /* <-- the multiply-add under test */
}

double snap(double f, double B, double lambda, double Lambda, int S, double U){
    return clampB(round_to_multiple(snap_pre(f, B, lambda, S, U), Lambda), B);
}
