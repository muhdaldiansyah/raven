// Only for Raven's pinned b13368 Ora process (one slot, MoE cache off).
// Keep llama_context::sched_copy_experts in charge of routing and padding.
#include "ggml-metal.h"
#include <dispatch/dispatch.h>
#include <atomic>
#include <cstdio>
#include <cstring>

namespace {
constexpr size_t max_ranges = 256;
struct Range {
    size_t offset, size;
};

struct Batch {
    ggml_backend_t backend;
    ggml_tensor * dst;
    const char * source;
    size_t capacity;
    Range ranges[max_ranges];
    size_t count;

    bool append(ggml_backend_t b, ggml_tensor * t, const void * data, size_t offset, size_t size) {
        if (b != backend || t != dst || count == max_ranges || offset > capacity ||
            size == 0 || size > capacity - offset || data != source + offset) {
            return false;
        }
        if (count && offset < ranges[count - 1].offset + ranges[count - 1].size) {
            return false;
        }
        ranges[count++] = {offset, size};
        return true;
    }

    void replay() const {
        for (size_t i = 0; i < count; ++i) {
            const auto r = ranges[i];
            ggml_backend_tensor_set_async(backend, dst, source + r.offset, r.offset, r.size);
        }
    }

    void transfer() const {
        // Prior GPU readers must finish before CPU writes. dispatch_apply joins
        // all writers before the scheduler can submit the consuming operation.
        ggml_backend_synchronize(backend);
        std::atomic<size_t> next{0};
        auto * index = &next;
        dispatch_apply(4, DISPATCH_APPLY_AUTO, ^(size_t) {
            for (size_t i; (i = index->fetch_add(1, std::memory_order_relaxed)) < count;) {
                const auto r = ranges[i];
                ggml_backend_tensor_set(dst, source + r.offset, r.offset, r.size);
            }
        });
    }
};

thread_local Batch * active;
struct Capture {
    explicit Capture(Batch & batch) { active = &batch; }
    ~Capture() { active = nullptr; }
};
std::atomic<ggml_backend_sched_copy_callback> original{nullptr};

void upload(ggml_backend_t b, ggml_tensor * t, const void * data, size_t offset, size_t size) {
    if (auto * batch = active) {
        if (batch->append(b, t, data, offset, size)) {
            return;
        }
        // An unexpected upload invalidates the entire batch. Forward it and
        // all subsequent calls in the same order as the original callback.
        active = nullptr;
        batch->replay();
    }
    ggml_backend_tensor_set_async(b, t, data, offset, size);
}

bool copy_experts(ggml_backend_t b, const ggml_tensor * src, ggml_tensor * dst,
                  ggml_cgraph * graph, void * user) {
    const auto callback = original.load();
    const auto * node = ggml_graph_n_nodes(graph) ? ggml_graph_node(graph, 0) : nullptr;
    // In b13368 MTL0 is the shared allocation type. MTL0_Private and
    // MTL0_Mapped are different types. Never write through a view.
    if (active || !node || node->op != GGML_OP_MUL_MAT_ID || node->src[0] != dst ||
        !node->src[2] || node->src[2]->ne[1] <= 1 || src->ne[2] <= 0 || src->ne[2] > 256 ||
        !src->data || !dst->data || !src->buffer || !dst->buffer || dst->view_src ||
        !ggml_backend_is_metal(b) || !ggml_backend_buffer_is_host(src->buffer) ||
        ggml_backend_buffer_get_type(dst->buffer) != ggml_backend_get_default_buffer_type(b) ||
        std::strcmp(ggml_backend_buffer_name(dst->buffer), "MTL0") != 0 ||
        src->type != dst->type || !ggml_are_same_shape(src, dst) || !ggml_are_same_stride(src, dst) ||
        !ggml_is_contiguous(src) || ggml_nbytes(src) != ggml_nbytes(dst)) {
        return callback(b, src, dst, graph, user);
    }

    Batch batch{b, dst, static_cast<const char *>(src->data), ggml_nbytes(dst), {}, 0};
    bool handled;
    {
        Capture capture(batch);
        handled = callback(b, src, dst, graph, user);
        if (!active) {
            return handled; // Already replayed in upload().
        }
    }
    if (batch.count) {
        if (!handled) {
            batch.replay();
        } else {
            batch.transfer();
            static std::atomic_flag reported = ATOMIC_FLAG_INIT;
            if (!reported.test_and_set()) {
                std::fputs("raven-ora: direct prefill active\n", stderr);
            }
        }
    }
    return handled;
}

void install(ggml_backend_sched_t sched, ggml_backend_sched_copy_callback callback, void * user) {
    if (callback && ggml_backend_sched_get_n_copies(sched) == 1) {
        ggml_backend_sched_copy_callback expected = nullptr;
        if (original.compare_exchange_strong(expected, callback) || expected == callback) {
            callback = copy_experts;
        }
    }
    ggml_backend_sched_set_copy_callback(sched, callback, user);
}

__attribute__((constructor))
void loaded() {
    std::fputs("raven-ora: direct prefill loaded\n", stderr);
}

__attribute__((used, section("__DATA,__interpose")))
const struct { void * replacement, * original; } hooks[] = {
    {(void *) install, (void *) ggml_backend_sched_set_copy_callback},
    {(void *) upload, (void *) ggml_backend_tensor_set_async},
};
}
