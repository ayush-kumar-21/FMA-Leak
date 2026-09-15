#include <stdio.h>
#include <math.h>
/* Drives the three source spellings in snap2.c over inputs targeted at the
   snapping decision boundary -- the region where a 1-ulp perturbation of the
   pre-snap value is most likely to change the snapped output.

   Prints one row per probe; the Makefile (target f5) diffs each column between a
   contracting and a non-contracting build.  Variant A must show 0 pre-snap
   divergence (its fused multiply is exact) and B and C must show > 0.  That
   contrast is the finding: contraction sensitivity is a property of the source
   spelling, not of the mechanism. */

double snapA_pre(double,double,double,int,double);
double snapB_pre(double,double,double,int,double);
double snapC_pre(double,double,double,int,double);
double snapA(double,double,double,double,int,double);
double snapB(double,double,double,double,int,double);
double snapC(double,double,double,double,int,double);

int main(void){
    double B=100.0, lambda=10.0, Lambda=16.0;
    long tested=0;
    for(int ds=0; ds<2; ds++){
      /* Neighbours at sensitivity 1, both non-degenerate: with f==0 the add
         `0 + sl*ln(U)` is exact and the FMA is inert (see drive.c). */
      double f = ds ? 2.0 : 1.0;
      for(int S=-1; S<=1; S+=2){
        for(int k=-8;k<=8;k++){
          double boundary=(k+0.5)*Lambda;            /* snap decision boundary */
          double U0=exp((boundary-f)/(S*lambda));    /* U placing pre exactly on it */
          if(!(U0>0.0&&U0<1.0)) continue;
          /* Walk 300 ulps below the preimage, then step up one ulp at a time.
             Stepping incrementally keeps this O(1) per probe; restarting the
             walk from U0 for every offset made it O(d). */
          double U=U0;
          for(int j=0;j<300;j++) U=nextafter(U,0.0);
          for(int d=-300; d<=300; d++){
            if(U>0.0&&U<1.0){
              printf("%d %d %d %d %a %a %a %a %a %a\n", ds,S,k,d,
                     snapA_pre(f,B,lambda,S,U), snapA(f,B,lambda,Lambda,S,U),
                     snapB_pre(f,B,lambda,S,U), snapB(f,B,lambda,Lambda,S,U),
                     snapC_pre(f,B,lambda,S,U), snapC(f,B,lambda,Lambda,S,U));
              tested++;
            }
            U=nextafter(U,1.0);
          }
        }
      }
    }
    fprintf(stderr,"tested=%ld\n",tested);
    return 0;
}
