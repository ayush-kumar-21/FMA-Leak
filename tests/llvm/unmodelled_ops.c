// FLAGS: -O2
// EXPECT: error:unmodelled
// The proof models no arithmetic between f(D) and the clamp. This path does a divide and two subtractions.
#include "dp_bound.h"
double f(double v, double bound, double lower, double sens) {
  return DP_BOUND_OPS(v / sens - bound - lower / sens, 0);
}
