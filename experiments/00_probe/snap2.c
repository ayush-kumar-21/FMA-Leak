#include <math.h>
static double clampB(double x,double B){ return x<-B?-B:(x>B?B:x); }
static double rtm(double x,double L){ return L*nearbyint(x/L); }

/* VARIANT A: noise materialised in its own statement; only  *S  is fused. S=+-1 is EXACT. */
double snapA(double f,double B,double lam,double Lam,int S,double U){
    double cf=clampB(f,B);
    double noise=lam*log(U);
    double pre=cf+(double)S*noise;
    return clampB(rtm(pre,Lam),B);
}
/* VARIANT B: one expression. GCC may fuse  cf + (lam*logU)  -- an INEXACT multiply. */
double snapB(double f,double B,double lam,double Lam,int S,double U){
    double cf=clampB(f,B);
    double pre=cf+(double)S*lam*log(U);
    return clampB(rtm(pre,Lam),B);
}
/* VARIANT C: sign folded into lambda (common real-world idiom) */
double snapC(double f,double B,double lam,double Lam,int S,double U){
    double cf=clampB(f,B);
    double sl=(double)S*lam;
    double pre=cf+sl*log(U);
    return clampB(rtm(pre,Lam),B);
}
