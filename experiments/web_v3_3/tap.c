// b13368 public C ABI, Darwin arm64 only. Observe the returned row, never retain it.
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/stat.h>
#include <time.h>
#include <math.h>
#include <limits.h>
#include <errno.h>

typedef struct llama_context ctx;
extern float *llama_get_logits_ith(ctx *, int32_t);
extern uint32_t llama_get_sampled_logits_count_ith(ctx *, int32_t);
extern int32_t *llama_get_sampled_candidates_ith(ctx *, int32_t);
extern uint32_t llama_get_sampled_candidates_count_ith(ctx *, int32_t);
extern float *llama_get_sampled_logits_ith(ctx *, int32_t);

static int sink = -1;
__attribute__((constructor)) static void init_tap(void) {
    const char *s = getenv("V33_FD");
    if (!s) return;
    char *end;
    long fd = strtol(s, &end, 10);
    struct stat st;
    if (*end || fd < 3 || fd > INT_MAX || fstat(fd, &st) ||
        !S_ISREG(st.st_mode) || st.st_uid != geteuid() || st.st_nlink ||
        (st.st_mode & 077)) return;
    sink = (int)fd;
}
static float *observe(ctx *c, int32_t i) {
    float *row = llama_get_logits_ith(c, i);
    if (sink < 0) return row;
    int saved = errno;
    uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    struct { int32_t index; uint32_t count; float local, search; uint64_t ns; }
        r = { i, llama_get_sampled_logits_count_ith(c,i), NAN, NAN, 0 };
    enum { L=37787, S=42106, N=248320 };
    if (row && r.count == N && !llama_get_sampled_logits_ith(c,i) &&
        llama_get_sampled_candidates_count_ith(c,i) == 0) {
        const int32_t *ids = llama_get_sampled_candidates_ith(c,i);
        if (ids && ids[L] == L && ids[S] == S) {
            r.local = row[L];
            r.search = row[S];
        }
    }
    r.ns = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-start;
    if (write(sink, &r, sizeof r) != sizeof r) _exit(74);
    errno = saved;
    return row;
}
__attribute__((used,section("__DATA,__interpose")))
static const struct {void *hook, *original;} tap = {(void *)observe,(void *)llama_get_logits_ith};
