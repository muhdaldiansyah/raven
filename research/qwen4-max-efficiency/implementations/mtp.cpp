// b13368 only. Measure completed work, explicitly forcing a fence after each process.
#include "llama-batch.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <dlfcn.h>
namespace {
std::atomic<llama_context *> draft;
llama_context * init(llama_model * m, llama_context_params params) {
    auto ctx = llama_init_from_model(m,params);
    if (params.ctx_type == LLAMA_CONTEXT_TYPE_MTP) draft.store(ctx);
    return ctx;
}
int32_t process(llama_context * c,llama_process_type type,llama_batch_ext * b) {
    static FILE * out=fopen(getenv("RAVEN_MTP_TRACE"),"wx");
    auto pc=__builtin_return_address(0);
    Dl_info info{};
    dladdr(pc,&info);
    auto n=b->tokens.size();
    auto t=clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    auto rc=llama_process(c,type,b);
    auto u=clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    if (!rc) llama_synchronize(c);
    auto v=clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    if(out) {
        fprintf(out,"%c,%zu,%zx,%llu,%llu,%llu,%d\n",c==draft.load()?'D':'T',n,
            uintptr_t(pc)-uintptr_t(info.dli_fbase),t,u,v,rc);
        fflush(out);
    }
    return rc;
}
__attribute__((used,section("__DATA,__interpose")))
const struct { void * replacement,*original; } hooks[]={
    {(void *)init,(void *)llama_init_from_model},
    {(void *)process,(void *)llama_process}
};
}
