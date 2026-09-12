#include <math.h>
/* Mironov snapping mechanism core (CCS 2012), faithful shape:
   S(f) = clamp_B( round_Lambda( clamp_B(f) + S * lambda * ln(U) ) )   */
static double clampB(double x, double B){ return x < -B ? -B : (x > B ? B : x); }

static double round_to_multiple(double x, double L){
    /* round-to-nearest-multiple-of-Lambda (Lambda a power of two) */
    double q = x / L;
    return L * nearbyint(q);
}

double snap(double f, double B, double lambda, double Lambda, int S, double U){
    double cf = clampB(f, B);
    double noise = lambda * log(U);          /* lambda * ln(U)  */
    double pre   = cf + (double)S * noise;   /* <-- the multiply-add under test */
    return clampB(round_to_multiple(pre, Lambda), B);
}
