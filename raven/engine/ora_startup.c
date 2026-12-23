// Interpose only in Raven's verified b13368 Ora process. Forward all other advice.
#include <libproc.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

static atomic_bool skipped;

__attribute__((constructor))
static void loaded(void) {
    fputs("raven-ora: startup filter loaded\n", stderr);
}

static int advise(void *addr, size_t length, int advice) {
    if (advice == POSIX_MADV_WILLNEED && length >= (10ULL << 30) && !atomic_load(&skipped)) {
        char path[PROC_PIDPATHINFO_MAXSIZE] = {0};
        if (proc_regionfilename(getpid(), (uint64_t)addr, path, sizeof(path)) > 0) {
            const char *name = strrchr(path, '/');
            if (name && length == 11868602656ULL &&
                strcmp(name + 1, "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf") == 0 &&
                !atomic_exchange(&skipped, true)) {
                fputs("raven-ora: skipped shard 1 WILLNEED\n", stderr);
                return 0;
            }
        }
        // On this pinned model the first whole-shard hint must have the exact known range.
        fputs("raven-ora: unexpected large startup mapping, stopping before prefetch\n", stderr);
        _exit(125);
    }
    return posix_madvise(addr, length, advice);
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { void *replacement, *original; } hook = {
    (void *)advise, (void *)posix_madvise
};
