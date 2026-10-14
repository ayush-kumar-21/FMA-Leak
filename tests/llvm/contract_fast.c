// FLAGS: -O2 -ffp-contract=fast
// EXPECT: note:contraction
// Under =fast the multiply and add carry the contract flag; the backend may fuse them. A note, not an error.
#include "dp_bound.h"
double ln_cr(double);
double f(double cf, double sl, double U) { return DP_BOUND_OPS(cf + sl * ln_cr(U), 2); }
