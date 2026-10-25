/* Cost of the mechanism per draw, in ns, same inputs for each:
     reference   snap_mechanism       MPFR log (Ziv loop) on every call
     fast        snap_mechanism_fast  plain libm, as a naive implementation writes it
     fast, same  fast_same (below)    the SAME arithmetic as ZivSnap with the
                                      certification removed -- the honest floor,
                                      so the overhead figure is certification alone
     zivsnap     snap_mechanism_zs    certified, exact fallback
   Usage: bench_zs [B lambda]   (default B=800, lambda=1) */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "snapping.h"

/* ZivSnap's arithmetic exactly, minus the error bound and the fallback. */
__attribute__((noinline)) static double fast_same(double f, double B, double lambda, double Lambda, int S, double U){
    double cf = f < -B ? -B : (f > B ? B : f), invL = 1.0 / Lambda;
    double q0 = cf * invL, ci = floor(q0), cr = (q0 - ci) * Lambda;
    double w = cr + (double)S * lambda * log(U);
    double qw = w * invL, fl = floor(qw), k = fl + (qw - fl >= 0.5 ? 1.0 : 0.0);
    double o = Lambda * (ci + k);
    return o < -B ? -B : (o > B ? B : o);
}

static double now(void){ struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e9 + t.tv_nsec; }

int main(int argc, char **argv){
    double B = argc > 1 ? atof(argv[1]) : 800.0, lam = argc > 2 ? atof(argv[2]) : 1.0;
    if (snap_check_params(B, lam)) { fprintf(stderr, "parameters outside Theorem 1's range\n"); return 1; }
    double Lam = snap_lambda_for(lam);
    enum { N = 1 << 20 };
    double *U = malloc(N * sizeof *U), *F = malloc(N * sizeof *F);
    int *S = malloc(N * sizeof *S);
    snap_rng r; snap_rng_seed(&r, 12345);
    for (int i = 0; i < N; i++) {
        U[i] = ustar_draw(&r);
        S[i] = (ustar_draw(&r) < 0.5) ? 1 : -1;
        F[i] = (ustar_draw(&r) * 2.0 - 1.0) * B * 0.5;     /* varied f in about (-B/2, B/2) */
    }
    volatile double sink = 0.0; double acc;
    double t;

    int NR = 1 << 16;                                      /* reference is ~100x slower */
    t = now(); acc = 0; for (int i = 0; i < NR; i++) acc += snap_mechanism(F[i], B, lam, Lam, S[i], U[i]); sink += acc;
    double ref = (now() - t) / NR;

    int REP = 20;
    t = now(); acc = 0; for (int k = 0; k < REP; k++) for (int i = 0; i < N; i++) acc += snap_mechanism_fast(F[i], B, lam, Lam, S[i], U[i]); sink += acc;
    double fast = (now() - t) / ((double)REP * N);

    t = now(); acc = 0; for (int k = 0; k < REP; k++) for (int i = 0; i < N; i++) acc += fast_same(F[i], B, lam, Lam, S[i], U[i]); sink += acc;
    double same = (now() - t) / ((double)REP * N);

    int NE = 1 << 17;
    t = now(); acc = 0; for (int i = 0; i < NE; i++) acc += snap_mechanism_exact(F[i], B, lam, Lam, S[i], U[i]); sink += acc;
    double exact_all = (now() - t) / NE;

    long ex = 0; int fl;
    t = now(); acc = 0; for (int k = 0; k < REP; k++) for (int i = 0; i < N; i++) { fl = 0; acc += snap_mechanism_zs(F[i], B, lam, Lam, S[i], U[i], &fl); ex += fl; } sink += acc;
    double zs = (now() - t) / ((double)REP * N);

    printf("B=%g lambda=%g\n", B, lam);
    printf("  %-34s %8.1f ns/draw\n", "reference (MPFR log every call)", ref);
    printf("  %-34s %8.1f ns/draw\n", "fast, uncertified, naive", fast);
    printf("  %-34s %8.1f ns/draw\n", "fast, uncertified, same arithmetic", same);
    printf("  %-34s %8.1f ns/draw   exact path: %ld / %d\n", "ZivSnap (certified)", zs, ex, REP * N);
    printf("  %-34s %8.1f ns/draw   (no certification branch)\n", "always-exact mode", exact_all);
    printf("  ZivSnap vs reference: %.0fx faster;  certification overhead (vs same arithmetic): %+.1f ns (%+.0f%%)\n",
           ref / zs, zs - same, 100.0 * (zs / same - 1.0));

    /* What the slow path costs when it does fire: draws within a few thousand ulps
       of a rounding tie, where certification must fail. */
    {
        double u0 = exp(-0.87), f0 = 0.37;           /* tie at y = -0.5 = 0.37 + S*lambda*ln U, S = +1, lambda = 1 (the default) */
        enum { NB = 20001 };
        double *nb = malloc(NB * sizeof *nb);
        double lo = u0, hi = u0; nb[0] = u0; int n = 1;
        for (int i = 1; i <= NB / 2; i++) { lo = nextafter(lo, 0.0); hi = nextafter(hi, 1.0); nb[n++] = lo; nb[n++] = hi; }
        long hits = 0; int e; t = now(); acc = 0;
        for (int k = 0; k < 20; k++) for (int i = 0; i < n; i++) { e = 0; acc += snap_mechanism_zs(f0, B, lam, Lam, 1, nb[i], &e); hits += e; }
        double tot = now() - t; sink += acc;
        if (hits) printf("  slow path, when taken: %.0f ns per call (%ld of %d near-tie draws)\n", tot / hits, hits, 20 * n);
        free(nb);
    }
    (void)sink; return 0;
}
