/* Phase 1 reference implementation tests. Dependency-free: assert macros + main. */
#include <stdio.h>
#include <math.h>
#include <string.h>
#include <stdint.h>
#include "snapping.h"
#include "ln_vectors.h"

static int failures = 0, checks = 0;

static void eq_d(const char *what, double got, double want){
    checks++;
    /* bit-exact: these are exactness claims, not approximations */
    if (memcmp(&got, &want, sizeof got) != 0) {
        failures++;
        printf("  FAIL %-46s got %-24.17g want %.17g\n", what, got, want);
    }
}

static void ok(const char *what, int cond){
    checks++;
    if (!cond) { failures++; printf("  FAIL %s\n", what); }
}

/* Spec docs/10-spec.md step #7: round to nearest multiple of Lambda,
   ties toward +inf. The probe's nearbyint() breaks ties to EVEN and is wrong
   at 8 -> 0 (want 16), 40 -> 32 (want 48), -24 -> -32 (want -16). */
static void test_snap_ties_toward_positive_infinity(void){
    const double L = 16.0;
    eq_d("snap(8, 16)   tie -> +inf",   snap_round(  8.0, L),  16.0);
    eq_d("snap(24, 16)  tie -> +inf",   snap_round( 24.0, L),  32.0);
    eq_d("snap(40, 16)  tie -> +inf",   snap_round( 40.0, L),  48.0);
    eq_d("snap(-8, 16)  tie -> +inf",   snap_round( -8.0, L),   0.0);
    eq_d("snap(-24, 16) tie -> +inf",   snap_round(-24.0, L), -16.0);
    eq_d("snap(-40, 16) tie -> +inf",   snap_round(-40.0, L), -32.0);
}

/* Step #7 also fixes the preimage: each output owns exactly [o-L/2, o+L/2). */
static void test_snap_preimage_is_half_open(void){
    const double L = 16.0;
    for (int kk = -3; kk <= 3; kk++) {
        double o = kk * L;
        eq_d("left endpoint belongs to o",  snap_round(o - L/2, L), o);
        eq_d("just below right belongs to o",
             snap_round(nextafter(o + L/2, -INFINITY), L), o);
        eq_d("right endpoint belongs to o+L", snap_round(o + L/2, L), o + L);
    }
}

/* Spec assumption #1: every double in (0,1) must be reachable. The 53-bit
   shortcut `(rand>>11)*2^-53` bottoms out at 2^-53 and can represent nothing
   below it; the geometric-exponent draw reaches the full range. */
static void test_ustar_reaches_below_the_53_bit_grid(void){
    eq_d("ustar(k=54, m=0) below 2^-53", ustar_assemble(54, 0), 0x1p-54);
    eq_d("ustar(k=200, m=0)",            ustar_assemble(200, 0), 0x1p-200);
}

static void test_ustar_binade_endpoints(void){
    eq_d("ustar(k=1, m=0)   == 0.5",  ustar_assemble(1, 0), 0.5);
    eq_d("ustar(k=2, m=0)   == 0.25", ustar_assemble(2, 0), 0.25);
    eq_d("ustar(k=1, m=max) == largest double < 1",
         ustar_assemble(1, (1ULL<<52)-1), nextafter(1.0, 0.0));
    eq_d("ustar(k=2, m=max) == largest double < 0.5",
         ustar_assemble(2, (1ULL<<52)-1), nextafter(0.5, 0.0));
}

/* Spec assumption #2. Reference values come from CPython's decimal at 80
   digits with the nearest double chosen by exact rational comparison -- an
   independent implementation, so this is not MPFR validating MPFR. */
static void test_ln_is_correctly_rounded(void){
    size_t bad = 0;
    for (size_t i = 0; i < LN_VECTORS_N; i++) {
        double got = ln_cr(LN_VECTORS[i].x);
        checks++;
        if (memcmp(&got, &LN_VECTORS[i].ln, sizeof got) != 0) {
            if (bad < 4)
                printf("  FAIL ln_cr(%a)  got %a  want %a\n",
                       LN_VECTORS[i].x, got, LN_VECTORS[i].ln);
            bad++;
            failures++;
        }
    }
    if (bad > 4) printf("  ... and %zu more ln_cr failures\n", bad - 4);
}

/* The oracle bisects on U*, so ln_cr must be monotone or the search is invalid.
   docs/20-oracle-design.md makes this a stated precondition. */
static void test_ln_is_monotone(void){
    int breaks = 0;
    double prev = -INFINITY;
    for (int k = 12; k >= 1; k--)
        for (uint64_t m = 0; m < (1ULL<<52); m += (1ULL<<48)) {
            double v = ln_cr(ustar_assemble(k, m));
            if (v < prev) breaks++;
            prev = v;
        }
    ok("ln_cr is monotone non-decreasing in U*", breaks == 0);
}

/* Spec assumption #9, and the side condition 1 <= Lambda/lambda < 2 it implies. */
static void test_lambda_is_smallest_power_of_two_at_least_lambda(void){
    eq_d("Lambda(10)  == 16",  snap_lambda_for(10.0), 16.0);
    eq_d("Lambda(16)  == 16",  snap_lambda_for(16.0), 16.0);   /* already a power of two */
    eq_d("Lambda(17)  == 32",  snap_lambda_for(17.0), 32.0);
    eq_d("Lambda(1)   == 1",   snap_lambda_for(1.0),   1.0);
    eq_d("Lambda(0.3) == 0.5", snap_lambda_for(0.3),   0.5);
    eq_d("Lambda(0.5) == 0.5", snap_lambda_for(0.5),   0.5);
}

static void test_lambda_ratio_side_condition(void){
    const double lams[] = {0.01, 0.3, 1.0, 1.5, 10.0, 16.0, 17.0, 1000.0, 1e6};
    for (size_t i = 0; i < sizeof(lams)/sizeof(lams[0]); i++) {
        double L = snap_lambda_for(lams[i]);
        double ratio = L / lams[i];
        ok("side condition 1 <= Lambda/lambda < 2", ratio >= 1.0 && ratio < 2.0);
    }
}

/* PLAN's demo() self-check, corrected by what the code actually does.
   The support is NOT simply the multiples of Lambda: spec step #8's outer clamp
   emits exactly +-B, and B need not lie on the grid -- Mironov requires only
   lambda < B < 2^46*lambda, never divisibility. At B=100, Lambda=16 the tails
   land on +-100, which is off-grid. So the honest invariant is:

       support  subset of  (multiples of Lambda)  union  {-B, +B}

   Both halves hold trivially for a mechanism that always returns 0, so
   non-degeneracy is asserted too -- the discipline F5 applies to the probe. */
static void test_support_is_on_grid_or_clamped_and_non_degenerate(void){
    const double B = 100.0, lambda = 10.0;
    const double L = snap_lambda_for(lambda);
    double seen[64]; int nseen = 0, off_grid = 0, out_of_bounds = 0, clamped = 0;
    for (int k = 1; k <= 16; k++)
        for (uint64_t m = 0; m < 4; m++) {
            double U = ustar_assemble(k, m * (1ULL<<50));
            for (int S = -1; S <= 1; S += 2) {
                double o = snap_mechanism(1.0, B, lambda, L, S, U);
                if (o == B || o == -B) clamped++;
                else if (o != L * floor(o / L)) off_grid++;
                if (!(fabs(o) <= B)) out_of_bounds++;
                int dup = 0;
                for (int i = 0; i < nseen; i++) if (seen[i] == o) dup = 1;
                if (!dup && nseen < 64) seen[nseen++] = o;
            }
        }
    ok("every output is a multiple of Lambda or exactly +-B", off_grid == 0);
    ok("every output lies within [-B, B]",                    out_of_bounds == 0);
    ok("mechanism is non-degenerate (>3 distinct outputs)",   nseen > 3);
    ok("the clamped tails are actually reached by this range", clamped > 0);
}

/* The corollary: choose B on the grid and the support really is pure. This is
   the condition PLAN's "support subset of multiples of Lambda" silently assumed,
   and it is worth stating because the oracle's atom count 2B/Lambda + 1 assumes
   it too (docs/20-oracle-design.md). */
static void test_support_is_pure_grid_when_B_is_a_multiple_of_lambda(void){
    const double lambda = 10.0;
    const double L = snap_lambda_for(lambda);
    const double B = 6 * L;              /* 96, on the grid */
    int off_grid = 0;
    for (int k = 1; k <= 16; k++)
        for (int S = -1; S <= 1; S += 2) {
            double o = snap_mechanism(1.0, B, lambda, L, S, ustar_assemble(k, 0));
            if (o != L * floor(o / L)) off_grid++;
        }
    ok("B a multiple of Lambda => support is exactly the grid", off_grid == 0);
}

/* Spec assumption #6: the inner clamp is exact, so a wildly out-of-range f is
   indistinguishable from f == +-B. */
static void test_inner_clamp_is_exact(void){
    const double B = 100.0, lambda = 10.0;
    double U = ustar_assemble(3, 12345ULL << 30);
    eq_d("clamp(+1e9) behaves as f=+B",
         snap_pre( 1e9, B, lambda, 1, U), snap_pre( B, B, lambda, 1, U));
    eq_d("clamp(-1e9) behaves as f=-B",
         snap_pre(-1e9, B, lambda, 1, U), snap_pre(-B, B, lambda, 1, U));
}

/* Assumption #1 end to end. A uniform draw on a 2^-53 grid would put ~100% of
   its mass in the top binades and could never produce the geometric tail, so
   the binade frequencies are what distinguishes the two. */
static void test_ustar_draw_is_in_unit_interval_and_geometric(void){
    snap_rng r; snap_rng_seed(&r, 12345);
    const int N = 200000;
    int binade[16] = {0}, outside = 0;
    for (int i = 0; i < N; i++) {
        double u = ustar_draw(&r);
        if (!(u > 0.0 && u < 1.0)) outside++;
        int e; frexp(u, &e);              /* u in [2^(e-1), 2^e) */
        int k = 1 - e;                    /* k >= 1 */
        if (k >= 1 && k < 16) binade[k]++;
    }
    ok("every draw lies strictly in (0,1)", outside == 0);
    ok("Pr[U in [0.5,1)] ~ 1/2",     fabs(binade[1]/(double)N - 0.5)   < 0.01);
    ok("Pr[U in [0.25,0.5)] ~ 1/4",  fabs(binade[2]/(double)N - 0.25)  < 0.01);
    ok("Pr[U in [0.125,0.25)] ~ 1/8", fabs(binade[3]/(double)N - 0.125) < 0.01);
}

/* Theorem 1 holds only when lambda < B < 2^46*lambda, with B*eta/lambda < 2^-7
   used inside the proof. Asserted at setup so a caller cannot quietly operate
   outside the regime the theorem covers. */
static void test_theorem_1_side_conditions(void){
    ok("valid params accepted",      snap_check_params(100.0, 10.0) == 0);
    ok("lambda >= B rejected",      (snap_check_params(10.0, 10.0) & SNAP_ERR_LAMBDA_GE_B) != 0);
    ok("B >= 2^46*lambda rejected", (snap_check_params(1e16, 10.0) & SNAP_ERR_B_TOO_LARGE) != 0);
    ok("non-finite lambda rejected",(snap_check_params(100.0, 0.0) & SNAP_ERR_LAMBDA_RANGE) != 0);

    /* docs/10-spec.md lists `B < 2^46*lambda` (the theorem's range) and
       `B*eta/lambda < 2^-7` (used inside the proof) as separate conditions.
       With Mironov's eta = 2^-53 they are the SAME constraint:
           B*eta/lambda < 2^-7  <=>  B < lambda * 2^-7 / 2^-53  =  lambda * 2^46.
       Asserted so the equivalence is a checked fact, not a coincidence. */
    int disagreements = 0;
    for (int e = 0; e <= 60; e++) {
        double lambda = 10.0, B = ldexp(lambda, e);
        unsigned err = snap_check_params(B, lambda);
        if (((err & SNAP_ERR_B_TOO_LARGE) != 0) != ((err & SNAP_ERR_ETA_RATIO) != 0))
            disagreements++;
    }
    ok("B < 2^46*lambda and B*eta/lambda < 2^-7 are one constraint",
       disagreements == 0);
}

/* snap_sum must agree with snap_mechanism whenever the summation is exact,
   so any later disagreement is attributable to the summation and nothing else. */
static void test_snap_sum_matches_the_scalar_mechanism_when_the_sum_is_exact(void){
    const double B = 100.0, lambda = 10.0;
    const double L = snap_lambda_for(lambda);
    const double U = ustar_assemble(3, 12345ULL << 30);
    const double one[1] = {1.0};
    const double halves[2] = {0.5, 0.5};          /* sums to 1.0 exactly */
    const double quarters[4] = {0.25, 0.25, 0.25, 0.25};
    for (int S = -1; S <= 1; S += 2) {
        double want = snap_mechanism(1.0, B, lambda, L, S, U);
        eq_d("snap_sum{1}      == snap_mechanism(1)", snap_sum(one, 1, B, lambda, L, S, U), want);
        eq_d("snap_sum{.5,.5}  == snap_mechanism(1)", snap_sum(halves, 2, B, lambda, L, S, U), want);
        eq_d("snap_sum{.25 x4} == snap_mechanism(1)", snap_sum(quarters, 4, B, lambda, L, S, U), want);
    }
}

static void test_snap_sum_is_left_to_right_as_written(void){
    /* 1 + 2^-53 + 2^-53 is 1 left-to-right (each tiny term is absorbed) but
       1 + 2^-52 if the two tiny terms are added to each other first. Pinning
       the as-written order is what makes reassociation detectable at all. */
    const double x[3] = {1.0, 0x1p-53, 0x1p-53};
    const double B = 100.0, lambda = 10.0;
    const double L = snap_lambda_for(lambda);
    const double U = ustar_assemble(2, 7777ULL << 32);
    eq_d("sum is left-to-right, not regrouped",
         snap_sum(x, 3, B, lambda, L, 1, U),
         snap_mechanism(1.0, B, lambda, L, 1, U));
}

int main(void){
    test_snap_ties_toward_positive_infinity();
    test_snap_preimage_is_half_open();
    test_ustar_reaches_below_the_53_bit_grid();
    test_ustar_binade_endpoints();
    test_ln_is_correctly_rounded();
    test_ln_is_monotone();
    test_lambda_is_smallest_power_of_two_at_least_lambda();
    test_lambda_ratio_side_condition();
    test_support_is_on_grid_or_clamped_and_non_degenerate();
    test_support_is_pure_grid_when_B_is_a_multiple_of_lambda();
    test_inner_clamp_is_exact();
    test_ustar_draw_is_in_unit_interval_and_geometric();
    test_snap_sum_matches_the_scalar_mechanism_when_the_sum_is_exact();
    test_snap_sum_is_left_to_right_as_written();
    test_theorem_1_side_conditions();
    printf("\n%d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
