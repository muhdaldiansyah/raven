// Isolated read replay. Input is byte ranges only. No model or graph is loaded.
#import <Metal/Metal.h>
#include <dispatch/dispatch.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <array>
#include <atomic>
#include <cstdio>
#include <ctime>
#include <algorithm>

namespace {
struct Span { size_t offset, length, index; };
struct Slot { char * at; size_t bytes; };
struct Time { uint64_t begin, end; };
uint64_t now() { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
bool readall(int fd, char *p, size_t bytes, size_t from) {
    while (bytes) {
        ssize_t n = pread(fd, p, bytes, from);
        if (n <= 0) return false;
        bytes -= n;
        p += n;
        from += n;
    }
    return true;
}
constexpr int N = 24;
constexpr size_t stride = 384*1024;
struct Method { const char * name; int readers; bool copy, map; };
constexpr Method methods[] = {
    {"pread",1,false,false}, {"pread",4,false,false}, {"pread",8,false,false},
    {"staged",4,true,false}, {"mmap",4,false,true}, {"mmap",8,false,true}
};
bool run(Method m, int layer, int pos, int fd, const char * map, const Span * ranges,
         Slot * slots, char * stage, const char * ref) {
    Time times[N];
    std::atomic<int> next{0};
    std::atomic<bool> success{true};
    auto queue = &next;
    auto valid = &success;
    auto tt = times;
    auto begin = now();
    dispatch_apply(m.readers, DISPATCH_APPLY_AUTO, ^(size_t) {
        for (int i; (i=queue->fetch_add(1))<N; ) {
            auto r = ranges[i];
            char * p = m.copy ? stage + i*stride : slots[i].at;
            tt[i].begin = now();
            if (m.map) memcpy(p,map+r.offset,r.length);
            else if (!readall(fd,p,r.length,r.offset)) valid->store(false);
            tt[i].end = now();
        }
    });
    auto loaded = now();
    if (m.copy) for (int i=0;i<N;i++) memcpy(slots[i].at, stage+i*stride, ranges[i].length);
    auto finish = now();
    if (!success.load()) return false;
    uint64_t queue_ns=0, ready_ns=0;
    size_t bytes=0;
    for (int i=0;i<N;i++) {
        auto r = ranges[i];
        if (memcmp(slots[i].at,ref+i*stride,r.length)) return false;
        bytes += r.length;
        queue_ns += times[i].begin-begin;
        if (i%3==2) ready_ns += m.copy ? finish-begin :
            std::max({times[i-2].end,times[i-1].end,times[i].end})-begin;
        memset(slots[i].at,0,r.length);
    }
    printf("%d,%d,%s,%d,%zu,%llu,%llu,%llu,%llu\n",layer,pos,m.name,m.readers,bytes,
           loaded-begin,finish-begin,queue_ns/N,ready_ns/8);
    fflush(stdout);
    return true;
}
}
int main(int argc, char **argv) {
    @autoreleasepool {
        bool reverse = argc==3 && !strcmp(argv[2],"reverse");
        if (argc!=2 && !reverse) return 2;
        int fd = open(argv[1],O_RDONLY);
        struct stat info;
        if (fd<0 || fstat(fd,&info) || info.st_size!=11868602656LL) return 3;
        auto map = (char *) mmap(nullptr,info.st_size,PROT_READ,MAP_PRIVATE,fd,0);
        if (map == MAP_FAILED) return 4;
        id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
        id<MTLBuffer> gpu = [dev newBufferWithLength:6*stride options:MTLResourceStorageModeShared];
        if (!gpu || !gpu.contents) return 5;
        static char cpu[18*stride], stage[N*stride], ref[N*stride];
        Slot slots[N];
        for (int i=0;i<N;i++) slots[i] = {i<18 ? cpu+i*stride : (char *)gpu.contents+(i-18)*stride,stride};
        memset(stage,1,sizeof(stage));
        puts("layer,order,method,readers,bytes,read_span_ns,total_ns,mean_queue_ns,ready_upper_ns");
        for (int row=0; row<6; ++row) {
            Span ranges[N];
            int layer;
            if (scanf("%d",&layer)!=1) return 6;
            for (int i=0;i<N;i++) {
                size_t from,len;
                if (scanf("%zu%zu",&from,&len)!=2 || !len || len>stride || from>(size_t)info.st_size-len) return 7;
                ranges[i]={from,len,(size_t)i};
                memset(slots[i].at,0,len);
                if (!readall(fd,ref+i*stride,len,from)) return 8;
            }
            for (int j=0;j<6;j++)
                if (!run(methods[((reverse ? 5-j : j)+row)%6],layer,j,fd,map,ranges,slots,stage,ref)) return 9;
        }
        munmap(map,info.st_size);
        close(fd);
    }
}
