#include <stdio.h>
#include <stdint.h>
#include <math.h>
double snap(double f,double B,double lambda,double Lambda,int S,double U);
int main(void){
    double B=100.0, lambda=10.0, Lambda=16.0;
    long hits=0, tested=0;
    for(int ds=0; ds<2; ds++){
      double f = ds ? 1.0 : 0.0;
      for(int S=-1; S<=1; S+=2){
        for(int k=-8;k<=8;k++){
          double boundary = (k+0.5)*Lambda;          /* snap decision boundary */
          double U0 = exp((boundary - f)/(S*lambda));/* U placing pre exactly on it */
          if(!(U0>0.0 && U0<1.0)) continue;
          /* walk a few hundred ulps either side of the boundary preimage */
          for(int d=-300; d<=300; d++){
            double U = U0;
            for(int j=0;j<(d<0?-d:d);j++) U = nextafter(U, d<0?0.0:1.0);
            if(!(U>0.0&&U<1.0)) continue;
            printf("%d %d %d %d %a\n", ds,S,k,d,snap(f,B,lambda,Lambda,S,U));
            tested++;
          }
        }
      }
    }
    fprintf(stderr,"tested=%ld\n",tested);
    return 0;
}
