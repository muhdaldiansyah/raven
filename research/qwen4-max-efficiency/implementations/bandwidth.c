// Bounded sequential DRAM read proxy. Four aligned chunks, observable sums.
#include <dispatch/dispatch.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
int main(void) {
    const size_t bytes = 192u << 20, count = bytes/sizeof(uint64_t);
    uint64_t *p = malloc(bytes), *sums = calloc(4,sizeof(*sums));
    if (!p || !sums) return 2;
    for(size_t i=0;i<count;i++) p[i]=i;
    for(int trial=0;trial<9;trial++) {
        uint64_t t=clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
        dispatch_apply(4,DISPATCH_APPLY_AUTO,^(size_t j){
            uint64_t sum=0;
            for(size_t i=j*count/4;i<(j+1)*count/4;i++) sum+=p[i];
            sums[j]=sum;
        });
        uint64_t dt=clock_gettime_nsec_np(CLOCK_UPTIME_RAW)-t;
        if(sums[0]+sums[1]+sums[2]+sums[3]!=count*(count-1)/2)return 3;
        printf("%d,%zu,%llu,%.3f\n",trial,bytes,dt,(double)bytes/dt);
    }
    free(p);free(sums);
}
