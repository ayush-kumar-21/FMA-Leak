// FLAGS: -O2 -fno-math-errno -fapprox-func
// EXPECT: error:approx-libm
// An approximate-function log: no correct-rounding promise at all.
#include "dp_bound.h"
#include <math.h>
double f(double cf, double sl, double U) { return DP_BOUND(cf + sl * log(U)); }
