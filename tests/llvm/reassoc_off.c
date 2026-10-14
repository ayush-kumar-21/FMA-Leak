// FLAGS: -O2
// EXPECT: clean
// Negative control for reassociation: the identical loop without -ffast-math is left in source order.
#include "dp_bound.h"
double f(const double *x, int n) {
  double s = 0.0;
  for (int i = 0; i < n; i++) s += x[i];
  return DP_BOUND(s);
}
