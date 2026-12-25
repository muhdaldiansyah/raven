// Private ABI of b13368 only. Serial llama-server, one slot, no graph changes.
// Time host calls, including waits. Do not interpret Metal graph return as completion.
#include "ggml-backend-impl.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <map>
#include <string>

#ifdef __OBJC__
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
typedef void *ggml_metal_device_t, *ggml_metal_library_t, *ggml_metal_event_t, *ggml_metal_pipelines_t;
#include "context.h"
#endif

namespace {
FILE * trace;
ggml_backend_i cpu, gpu;
uintptr_t base;
auto now() { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

void sync_gpu(ggml_backend_t b) {
    auto pc = reinterpret_cast<uintptr_t>(__builtin_return_address(0));
#ifdef __OBJC__
    // Default single-thread encoding puts each chunk in cmd_bufs_ext.
    // Retain across synchronize, without adding another GPU wait.
    auto ctx = static_cast<struct ggml_metal *>(b->context);
    NSArray *pending = ctx->cmd_buf_last ? [ctx->cmd_bufs_ext copy] : nil;
#endif
    auto t = now();
    gpu.synchronize(b);
    auto u = now();
    fprintf(trace, "W\t%llu\t%llu\t%zx\n", t, u, pc-base);
#ifdef __OBJC__
    for (id<MTLCommandBuffer> cb in pending) {
        fprintf(trace, "G\t%.0f\t%.0f\t%zx\n",cb.GPUStartTime*1e9,cb.GPUEndTime*1e9,pc-base);
    }
    [pending release];
#endif
}

template<bool metal> ggml_status compute(ggml_backend_t b, ggml_cgraph *g) {
    auto t = now();
    auto status = (metal ? gpu : cpu).graph_compute(b, g);
    auto u = now();
    int n = ggml_graph_n_nodes(g);
    if (n == 0) return status;
    auto a = ggml_graph_node(g, 0), z = ggml_graph_node(g, n-1);
    static std::map<std::string,size_t> seen;
    std::string key = std::string(a->name)+"|"+z->name+"|"+std::to_string(n)+"|"+std::to_string(a->ne[1]);
#ifdef __OBJC__
    key += "|" + std::to_string(a->ne[2]) + "|" + std::to_string(a->src[0] ? a->src[0]->ne[2] : 0);
#endif
    auto it = seen.emplace(key, seen.size());
    size_t id = it.first->second;
    fprintf(trace,"%s\t%llu\t%llu\t%zu\n",metal ? "M":"C",t,u,id);
    if (it.second) {
        for (int i = 0; i < n; i++) {
            auto p = ggml_graph_node(g,i);
            fprintf(trace,"N\t%zu\t%s\t%s\t%lld\t%lld",id,ggml_op_name(p->op),p->name,p->ne[0],p->ne[1]);
            for (auto s : p->src) if (s) fprintf(trace,"\t%s",s->name);
            fputc('\n',trace);
        }
    }
    return status;
}

ggml_backend_sched_t install(ggml_backend_t *bs, ggml_backend_buffer_type_t *bufs, int n, size_t size, bool parallel, bool offload) {
    auto sched = ggml_backend_sched_new(bs, bufs, n, size, parallel, offload);
    const char *path = getenv("RAVEN_SPLIT_TRACE");
    if (!path || parallel) return sched;
    if (!trace) {
        trace = fopen(path,"wx");
        if (!trace) return sched;
        Dl_info info{};
        dladdr((void *)ggml_backend_sched_new,&info);
        base = reinterpret_cast<uintptr_t>(info.dli_fbase);
    }
    for (int i=0; i<n; i++) {
        auto &f = bs[i]->iface;
        auto type = ggml_backend_dev_type(bs[i]->device);
        if (type == GGML_BACKEND_DEVICE_TYPE_GPU && f.synchronize && f.synchronize != sync_gpu) {
            gpu = f;
            f.graph_compute = compute<true>;
            f.synchronize = sync_gpu;
        } else if (type == GGML_BACKEND_DEVICE_TYPE_CPU && f.graph_compute != compute<false>) {
            cpu = f;
            f.graph_compute = compute<false>;
        }
        fprintf(trace,"B\t%s\n",ggml_backend_name(bs[i]));
    }
    return sched;
}

__attribute__((used,section("__DATA,__interpose")))
const struct { void *sub, *orig; } hooks[] = {
    {(void *)install,(void *)ggml_backend_sched_new},
};
}
