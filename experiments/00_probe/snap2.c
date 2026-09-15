#include <math.h>
/* Contraction-sensitivity map.  Three source spellings of the SAME mathematical
   mechanism.  Whether contraction perturbs anything depends on WHICH multiply the
   compiler fuses, which is a source-level association detail invisible at the
   algorithm level.  Day-0's F3 was vacuous for exactly this reason: it used
   variant A, whose fused multiply is exact.  See docs/00-day0-findings.md.

   Each variant defines its pre-snap value in ONE place and the full mechanism in
   terms of it -- an earlier revision duplicated the expression and the two drifted. */

static double clampB(double x,double B){ return x<-B?-B:(x>B?B:x); }
static double rtm(double x,double L){ return L*nearbyint(x/L); }

/* VARIANT A: noise materialised in its own statement; only *S is fused.
   S = +-1 is EXACT, so the fusion is a numerical no-op.  Expect 0 divergence. */
double snapA_pre(double f,double B,double lam,int S,double U){
    double cf=clampB(f,B);
    double noise=lam*log(U);
    return cf+(double)S*noise;
}

/* VARIANT B: one expression.  `(double)S*lam` associates first, so the fused
   multiply is (S*lam)*log(U) -- INEXACT.  Expect divergence. */
double snapB_pre(double f,double B,double lam,int S,double U){
    double cf=clampB(f,B);
    return cf+(double)S*lam*log(U);
}

/* VARIANT C: sign folded into the scale.  This is what every deployed
   implementation does (smartnoise `sign * lambda`, Covington `sign * 1/eps'`,
   diffprivlib `scale * (-1)**bit`).  Fused multiply is INEXACT. */
double snapC_pre(double f,double B,double lam,int S,double U){
    double cf=clampB(f,B);
    double sl=(double)S*lam;          /* exact: sign-bit flip */
    return cf+sl*log(U);
}

double snapA(double f,double B,double lam,double Lam,int S,double U){ return clampB(rtm(snapA_pre(f,B,lam,S,U),Lam),B); }
double snapB(double f,double B,double lam,double Lam,int S,double U){ return clampB(rtm(snapB_pre(f,B,lam,S,U),Lam),B); }
double snapC(double f,double B,double lam,double Lam,int S,double U){ return clampB(rtm(snapC_pre(f,B,lam,S,U),Lam),B); }
