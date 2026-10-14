// FLAGS: -O2
// EXPECT: note:contraction
// The reference build at -O2. clang's default -ffp-contract=on fuses sl*ln + cf: a note, never an error.
#include "dp_bound.h"
double ln_cr(double);
double f(double cf, double sl, double U) { return DP_BOUND_OPS(cf + sl * ln_cr(U), 2); }
