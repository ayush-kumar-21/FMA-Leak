// FLAGS: -O2
// EXPECT: error:double-rounding
// A double product rounded again to float: two roundings where the proof allows one.
#include "dp_bound.h"
double f(double a, double b) {
  float r = (float)(a * b);
  return DP_BOUND(r);
}
