// FLAGS: -O2 -fno-math-errno
// EXPECT: warn:libm
// EXPECT-NOT: error
// Plain libm log: not guaranteed correctly rounded, which the proof needs. A warning, not an error.
#include "dp_bound.h"
#include <math.h>
double f(double cf, double sl, double U) { return DP_BOUND(cf + sl * log(U)); }
