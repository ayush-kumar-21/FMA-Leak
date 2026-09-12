#include <math.h>
/* isolate ONLY the pre-snap arithmetic: cf + S*lam*ln(U) */
double pre(double cf,double sl,double U){ return cf + sl*log(U); }
