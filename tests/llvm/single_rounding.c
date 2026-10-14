// FLAGS: -O2
// EXPECT: clean
// Negative control for double rounding: the product is rounded once, in its own type.
#include "dp_bound.h"
double f(double a, double b) { return DP_BOUND(a * b); }
