// FLAGS: -O2 -ffast-math
// EXPECT: error:reassociation
// snap_sum's accumulation under -ffast-math: reassociable, and the optimizer vectorises it.
#include "dp_bound.h"
double f(const double *x, int n) {
  double s = 0.0;
  for (int i = 0; i < n; i++) s += x[i];
  return DP_BOUND(s);
}
