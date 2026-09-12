#include <stdio.h>
#include <stdint.h>
#include <math.h>
double pre(double,double,double);
static uint64_t s=0x9E3779B97F4A7C15ULL;
static uint64_t xr(){ s^=s<<13; s^=s>>7; s^=s<<17; return s; }
int main(void){
  double cf=1.0, sl=10.0;   /* cf != 0: with cf==0 the add is exact and FMA is inert */
  for(long i=0;i<1000000;i++){
    uint64_t m; do { m = xr() >> 11; } while (m == 0);
    double U=(double)m*0x1.0p-53;          /* uniform (0,1); see drive.c */
    printf("%a\n", pre(cf,sl,U));
  }
  return 0;
}
