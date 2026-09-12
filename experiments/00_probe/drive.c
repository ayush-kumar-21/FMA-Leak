#include <stdio.h>
#include <stdint.h>
#include <math.h>
double snap(double f,double B,double lambda,double Lambda,int S,double U);
static uint64_t s=0x243F6A8885A308D3ULL;
static uint64_t xr(){ s^=s<<13; s^=s>>7; s^=s<<17; return s; }
int main(void){
    /* eps=0.1 -> lambda=10; Lambda = smallest power of 2 >= lambda = 16 */
    double B=100.0, lambda=10.0, Lambda=16.0;
    /* neighbouring datasets differ by one record: f(D)=0, f(D')=1 (sensitivity 1) */
    for(int ds=0; ds<2; ds++){
        double f = ds ? 1.0 : 0.0;
        for(long i=0;i<2000000;i++){
            uint64_t r=xr();
            double U = (double)((r>>11)|1) * 0x1.0p-53;  /* uniform (0,1), nonzero */
            int S = (r&1)?1:-1;
            double o = snap(f,B,lambda,Lambda,S,U);
            printf("%d %.17g %a\n", ds, o, o);
        }
    }
    return 0;
}
