// b13368 only, one slot, no competing eval callback. This serializes the graph.
// Capture indices, never alter output. Exclude run from throughput comparisons.
#include "ggml-backend.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

namespace {
FILE * out;
bool observe(ggml_tensor * t, bool ask, void *) {
    const bool ple = t->op == GGML_OP_GET_ROWS && t->src[0] &&
        (std::strstr(t->src[0]->name, "per_layer_token_embd") || t->src[0]->ne[1] > 1000000);
    const bool top = std::strncmp(t->name, "ffn_moe_topk-", 13) == 0;
    if (ask) return ple || top;
    if (!ple && !top) return true;
    ggml_tensor * ids = ple ? t->src[1] : t;
    if (!ids || ids->type != GGML_TYPE_I32 || ids->nb[0] != 4 ||
        ids->ne[0] <= 0 || ids->ne[0] > 1048576 || ids->ne[1] <= 0 ||
        ids->ne[1] > 16384 || ids->ne[2] != 1 || ids->ne[3] != 1) return true;
    std::vector<int32_t> row(ids->ne[0]);
    for (int64_t j = 0; j < ids->ne[1]; ++j) {
        ggml_backend_tensor_get(ids, row.data(), j * ids->nb[1], row.size() * 4);
        std::fprintf(out, "%s,%lld,%lld", ple ? "ple" : t->name, ids->ne[1], j);
        for (int32_t v : row) std::fprintf(out, ",%d", v);
        std::fputc('\n', out);
    }
    std::fflush(out);
    return true;
}
void install(ggml_backend_sched_t sched, ggml_backend_sched_eval_callback cb, void * data) {
    if (!cb) {
        static FILE * file = []() -> FILE * {
            const char * name = std::getenv("RAVEN_ROUTES");
            return name ? std::fopen(name, "wx") : nullptr;
        }();
        if (file) {
            out = file;
            cb = observe;
        }
    }
    ggml_backend_sched_set_eval_callback(sched, cb, data);
}
__attribute__((used, section("__DATA,__interpose")))
const struct { void * replacement, * original; } hook = {
    (void *) install, (void *) ggml_backend_sched_set_eval_callback
};
}
