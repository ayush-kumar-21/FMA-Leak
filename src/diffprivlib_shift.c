/* C port of diffprivlib's shift/scale around the snapping mechanism (docs/40-deployed-audit.md,
   defect 3). Mironov's proof clamps symmetrically about zero at sensitivity 1 and models NO shift
   or scale; diffprivlib does these floating-point operations outside the proof:

       value_scaled = value / self.sensitivity
       return value_scaled - self._bound - (self.lower / self.sensitivity)       # forward
       return (value + self._bound) * self.sensitivity + self.lower              # reverse

   Each is tagged as a proof-bounded step that the proof models at zero roundings. */
#include "dp_bound.h"

double dp_shift_forward(double value, double bound, double lower, double sensitivity) {
    return DP_BOUND_OPS(value / sensitivity - bound - lower / sensitivity, 0);
}

double dp_shift_reverse(double value, double bound, double lower, double sensitivity) {
    return DP_BOUND_OPS((value + bound) * sensitivity + lower, 0);
}
