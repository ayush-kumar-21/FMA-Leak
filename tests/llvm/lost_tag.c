// FLAGS: -O2
// EXPECT: error:lost-tag
// The tagged value is never used, so the optimizer deletes the tag with it.
#include "dp_bound.h"
double f(double a) {
  double unused = DP_BOUND(a * a);
  (void)unused;
  return a;
}
