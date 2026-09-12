#include <stdio.h>
#include <stdint.h>
#include <math.h>
double snap(double f,double B,double lambda,double Lambda,int S,double U);
double snap_pre(double f,double B,double lambda,int S,double U);
static uint64_t s=0x243F6A8885A308D3ULL;
static uint64_t xr(){ s^=s<<13; s^=s>>7; s^=s<<17; return s; }
int main(void){
    /* eps=0.1 -> lambda=10; Lambda = smallest power of 2 >= lambda = 16 */
    double B=100.0, lambda=10.0, Lambda=16.0;
    /* Neighbouring datasets, sensitivity 1.  NOT 0 and 1: when clamp(f)==0 the
       add `0 + sl*ln(U)` is exact, so the FMA is inert and the comparison
       measures nothing.  1 and 2 are equally valid neighbours and both
       genuinely exercise the contraction. */
    for(int ds=0; ds<2; ds++){
        double f = ds ? 2.0 : 1.0;
        for(long i=0;i<2000000;i++){
            uint64_t r=xr();
            /* `|1` would force an odd numerator, halving the reachable set to
               2^52 values.  Reject zero instead: both builds run identical
               code so their streams stay in lockstep. */
            uint64_t m; do { m = xr() >> 11; } while (m == 0);
            double U = (double)m * 0x1.0p-53;           /* uniform (0,1) */
            int S = (r&1)?1:-1;
            double o = snap(f,B,lambda,Lambda,S,U);
            /* col4 = pre-snap: the guard that F3 is not vacuous */
            printf("%d %.17g %a %a\n", ds, o, o, snap_pre(f,B,lambda,S,U));
        }
    }
    return 0;
}
