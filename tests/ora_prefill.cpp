// Native b13368 regression test on the reference M2. See docs/ARCHITECTURE.md.
#include "../raven/engine/ora_prefill.cpp"
#include <cassert>
#include <vector>
#ifdef NDEBUG
#error Assertions must be enabled
#endif

enum Mode { direct, overlap, declined, interrupted, single };

static bool route(ggml_backend_t b, const ggml_tensor * src, ggml_tensor * dst,
                  ggml_cgraph *, void * user) {
    const Mode mode = *static_cast<Mode *>(user);
    assert((active != nullptr) == (mode != single));
    auto bytes = static_cast<const char *>(src->data);
    const size_t step = src->nb[2];
    for (size_t i = 0; i < 256; i += 2) {
        upload(b, dst, bytes + i * step, i * step, step + 512);
        if (mode == interrupted) {
            throw interrupted;
        }
        if (mode == overlap && i == 2) {
            upload(b, dst, bytes + i * step, i * step, step);
            assert(!active);
        }
    }
    assert((active != nullptr) == (mode == direct || mode == declined));
    return mode != declined;
}

int main() {
    auto metal = ggml_backend_metal_init();
    assert(metal);
    auto host = ggml_init({1024 * 1024, nullptr, true});
    auto device = ggml_init({1024 * 1024, nullptr, true});
    auto src = ggml_new_tensor_3d(host, GGML_TYPE_F32, 128, 8, 256);
    auto dst = ggml_dup_tensor(device, src);
    auto ids = ggml_new_tensor_2d(device, GGML_TYPE_I32, 8, 4);
    auto x = ggml_new_tensor_3d(device, GGML_TYPE_F32, 128, 1, 4);
    auto graph = ggml_new_graph_custom(device, 16, false);
    ggml_build_forward_expand(graph, ggml_mul_mat_id(device, dst, x, ids));
    auto cpu_buf = ggml_backend_alloc_ctx_tensors_from_buft(host, ggml_backend_cpu_buffer_type());
    auto gpu_buf = ggml_backend_alloc_ctx_tensors(device, metal);
    assert(cpu_buf && gpu_buf);

    const size_t n = ggml_nbytes(src);
    auto data = static_cast<char *>(src->data);
    Batch test{metal, dst, data, n, {}, 0};
    assert(!test.append(metal, dst, data, SIZE_MAX, 1));
    assert(!test.append(metal, dst, data, 0, n + 1));
    assert(!test.append(metal, dst, data + 1, 0, 1));
    assert(!test.append(metal, src, data, 0, 1));
    assert(!test.append(metal, dst, data, 0, 0));
    assert(test.append(metal, dst, data + n - 1, n - 1, 1));
    assert(!test.append(metal, dst, data, 0, 1));

    original.store(route);
    std::vector<char> expected(n), result(n);
    for (Mode mode : {interrupted, direct, overlap, declined, single}) {
        ids->ne[1] = mode == single ? 1 : 4;
        for (size_t i = 0; i < n; ++i) {
            data[i] = static_cast<char>(i * 11 + i / 4096 + mode);
        }
        std::memset(expected.data(), 0x55, n);
        ggml_backend_tensor_set(dst, expected.data(), 0, n);
        for (size_t i = 0; i < n; i += 2 * src->nb[2]) {
            std::memcpy(expected.data() + i, data + i, src->nb[2] + 512);
        }
        try {
            bool handled = copy_experts(metal, src, dst, graph, &mode);
            assert(mode != interrupted && handled == (mode != declined));
        } catch (Mode e) {
            assert(mode == interrupted && e == interrupted && !active);
            upload(metal, dst, expected.data(), 0, n);
        }
        assert(!active);
        ggml_backend_synchronize(metal);
        ggml_backend_tensor_get(dst, result.data(), 0, n);
        assert(result == expected);
    }
    ggml_backend_buffer_free(gpu_buf);
    ggml_backend_buffer_free(cpu_buf);
    ggml_free(device);
    ggml_free(host);
    ggml_backend_free(metal);
    std::puts("PASS: direct, overlap, declined, interrupted, single");
}
