// FLAGS: -O2 -ffp-contract=off
// EXPECT: clean
// Negative control for contraction: with contraction off there is nothing to report.
#include "dp_bound.h"
double ln_cr(double);
double f(double cf, double sl, double U) { return DP_BOUND_OPS(cf + sl * ln_cr(U), 2); }
