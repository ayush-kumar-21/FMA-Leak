#ifndef SNAPPING_H
#define SNAPPING_H
#include <stdint.h>
/* Round x to the nearest multiple of Lambda, ties toward +inf (spec step #7). */
double snap_round(double x, double Lambda);

/* Spec assumption #1: U* is drawn over D n (0,1) proportional to ulp, i.e.
   exponent ~ Geom(1/2) and significand ~ U{0,1}^52.  Assembles the double
   2^-k * (1 + m/2^52) for k >= 1 and m in [0, 2^52).  Splitting assembly from
   the bit source is what makes the small-exponent reach testable at all: under
   the real draw, Pr[U* < 2^-53] = 2^-53, so no sampling test can reach it. */
double ustar_assemble(int k, uint64_t significand52);

/* Spec assumption #2: a correctly rounded natural log -- exactly ONE rounding,
   relative error <= 1+eta.  crlibm is not packaged on most platforms (absent on
   MSYS2, Debian, Homebrew), so this uses MPFR with a Ziv loop: recompute at
   increasing precision until the result is provably unambiguous when rounded to
   double.  Note this is NOT `mpfr_log at 118 bits then to_f64` -- that is a
   double rounding, and is exactly the smartnoise-core defect (spec step #4). */
double ln_cr(double x);

/* Spec assumption #9: Lambda is exactly the smallest power of two >= lambda.
   The proof's side condition 1 <= Lambda/lambda < 2 follows from it. */
double snap_lambda_for(double lambda);

/* The mechanism. Assumptions #3-#8 live here.

   snap_pre is the pre-snap value, exposed separately because the Phase 2 oracle
   bisects on it (docs/20-oracle-design.md) and because keeping the multiply-add
   in exactly one place is what stops a guard from measuring a copy of itself.
   The sign is folded into the scale -- sl = S*lambda, then cf + sl*ln(U) -- as
   every deployed implementation does. That shape decides whether the fusable
   multiply is exact, which is what made day-0's F3 vacuous. */
double snap_pre(double f, double B, double lambda, int S, double U);
double snap_mechanism(double f, double B, double lambda, double Lambda, int S, double U);

/* The other half of assumption #1: the draw itself. Exponent ~ Geom(1/2),
   significand ~ U{0,1}^52, assembled by ustar_assemble. Deterministic given a
   seed so experiments are reproducible. */
typedef struct { uint64_t s; } snap_rng;
void   snap_rng_seed(snap_rng *r, uint64_t seed);
double ustar_draw(snap_rng *r);

/* Theorem 1's side conditions, asserted at setup rather than assumed:
   lambda < B < 2^46*lambda, and the proof-internal B*eta/lambda < 2^-7.
   Returns 0 if every condition holds, otherwise a bitmask of SNAP_ERR_*.
   Mironov's eta is the LARGEST value with 1 (+) eta == 1, i.e. 2^-53 --
   half the usual C DBL_EPSILON. Getting that factor of two wrong silently
   doubles the reported epsilon correction term. */
#define SNAP_ERR_LAMBDA_GE_B   1u
#define SNAP_ERR_B_TOO_LARGE   2u
#define SNAP_ERR_ETA_RATIO     4u
#define SNAP_ERR_LAMBDA_RANGE  8u
unsigned snap_check_params(double B, double lambda);

/* The mechanism over a dataset, with f(D) computed as a floating-point sum.

   This is the realistic shape for a DP sum query, and it is the ONLY place in
   the mechanism a compiler can REASSOCIATE: `cf + sl*ln(U)` has no associative
   structure to exploit, which is why -ffast-math is inert on snap_pre. A
   summation has one, and -ffast-math vectorises it across SIMD lanes. */
double snap_sum(const double *x, int n, double B, double lambda,
                double Lambda, int S, double U);

/* ---- ZivSnap: a compiler-invariant snapping mechanism ------------------------

   snap_mechanism above is a transcription of the spec, and so inherits the spec's
   slack: its output depends on how the compiler rounded the pre-snap value, and
   the proof accounts for that with eta terms. ZivSnap removes the dependence.

   It returns the output of the IDEAL mechanism -- clamp(round(clamp(f) + S*lambda*ln U))
   evaluated in exact real arithmetic -- for every input, under any build whose
   arithmetic stays inside a stated error envelope (see SNAP_ENV in snapping.c:
   libm log within 8 ulp, every + and * within 1 ulp, which covers contraction,
   x87 excess precision, and double rounding).

   How: f is split exactly into Lambda*c_int + c_frac, so only w = c_frac + noise
   (c_frac < Lambda) is computed in floating point, together with an absolute
   error bound err. If w is farther than err from a rounding tie the answer is
   certified. Otherwise (probability ~ 2^-46 per call, for ANY f and B) it is
   decided exactly, with
   MPFR interval arithmetic and directed rounding, doubling precision until the
   interval rounds to a single value. y is irrational, so it never sits exactly
   on a rounding boundary and the loop terminates.

   *exact is set to 1 when the slow path was taken (NULL allowed).
   Preconditions: snap_check_params(B, lambda) == 0 and Lambda a power of two. */
double snap_mechanism_zs(double f, double B, double lambda, double Lambda,
                         int S, double U, int *exact);

/* Always the exact path: identical output to snap_mechanism_zs, but every call goes
   through MPFR, so there is no certification branch whose outcome depends on f(D).
   ~100x slower than the fast path. MPFR's own timing is not guaranteed constant, so
   this removes the designed data-dependent branch, not every timing variation. */
double snap_mechanism_exact(double f, double B, double lambda, double Lambda,
                            int S, double U);

/* The same fast path with NO certification: what a plain libm implementation
   does. Present so the experiments can show the difference, not for use. */
double snap_mechanism_fast(double f, double B, double lambda, double Lambda,
                           int S, double U);

#endif
