/* diffprivlib's Laplace sampler and output, ported arithmetic-for-arithmetic (docs/73-second-mechanism.md).

   Source (diffprivlib/mechanisms/laplace.py, class Laplace):

       def _laplace_sampler(unif1, unif2, unif3, unif4):
           return np.log(1 - unif1) * np.cos(np.pi * unif2) + np.log(1 - unif3) * np.cos(np.pi * unif4)
       ...
       scale = self.sensitivity / (self.epsilon - np.log(1 - self.delta))
       return value - scale * standard_laplace

   LAP_MODE selects the log and cos the build delivers: 0 the platform libm, 1 correctly rounded (MPFR).
   numpy runs each operation as its own ufunc, so it never contracts; this C port is where a compiler's
   contraction of `a*b + c*d` and of `v - scale*noise` can be switched on and off. */
#include <math.h>
#include <mpfr.h>

#ifndef LAP_MODE
#define LAP_MODE 0
#endif

#define LAP_PI 3.141592653589793

#if LAP_MODE == 1
static double cr_log(double x){
    mpfr_t a; mpfr_init2(a, 53);
    mpfr_set_d(a, x, MPFR_RNDN); mpfr_log(a, a, MPFR_RNDN);
    double r = mpfr_get_d(a, MPFR_RNDN); mpfr_clear(a); return r;
}
static double cr_cos(double x){
    mpfr_t a; mpfr_init2(a, 53);
    mpfr_set_d(a, x, MPFR_RNDN); mpfr_cos(a, a, MPFR_RNDN);
    double r = mpfr_get_d(a, MPFR_RNDN); mpfr_clear(a); return r;
}
#define LN(x) cr_log(x)
#define COS(x) cr_cos(x)
#else
#define LN(x) log(x)
#define COS(x) cos(x)
#endif

double lap_noise(double u1, double u2, double u3, double u4){
    return LN(1.0 - u1) * COS(LAP_PI * u2) + LN(1.0 - u3) * COS(LAP_PI * u4);
}

double lap_output(double value, double scale, double u1, double u2, double u3, double u4){
    return value - scale * lap_noise(u1, u2, u3, u4);
}
