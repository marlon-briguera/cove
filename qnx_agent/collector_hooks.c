/*
 * Target-side collector hooks.
 *
 * Two backends behind one client API:
 *   - gcov: __gcov_dump() writes .gcda into /dev/shmem, then the bytes are
 *     streamed to /dev/coverage as CHUNK records.
 *   - pc:   -finstrument-functions callbacks append call-site PCs and send
 *     them as PC records.
 *
 * Never touches guest disk: the gcov prefix is always /dev/shmem.
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <dirent.h>
#include <sys/stat.h>
#include <time.h>
#include <sys/neutrino.h>

#include "coverage_proto.h"

/* Provided by libgcov.a; declared here because QNX ships no <gcov.h>. */
extern void __gcov_dump(void);

#define COVE_CHID_PATH "/dev/shmem/coverage.chid"
/* /dev/shmem is a flat RAM fs: mkdir() returns ENOSYS, so a large STRIP value
 * makes libgcov drop the .gcda straight into /dev/shmem with no subdirs. */
#define COVE_GCOV_PREFIX "/dev/shmem"
#define COVE_GCOV_STRIP "99"

/* ---- client plumbing -------------------------------------------------- */

static void cove_sleep_ms(unsigned ms)
{
    struct timespec ts = { (time_t)(ms / 1000u), (long)(ms % 1000u) * 1000000L };
    nanosleep(&ts, NULL);
}

static int read_pid_chid(int *pid, int *chid)
{
    int fd = open(COVE_CHID_PATH, O_RDONLY);
    if (fd < 0) return -1;

    char buf[32] = {0};
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return -1;
    return sscanf(buf, "%d %d", pid, chid) == 2 ? 0 : -1;
}

static int wait_pid_chid(int *pid, int *chid, int attempts)
{
    for (int i = 0; i < attempts; i++) {
        if (read_pid_chid(pid, chid) == 0) return 0;
        cove_sleep_ms(10);
    }
    return -1;
}

int cove_connect(void)
{
    int pid = 0, chid = 0;
    if (wait_pid_chid(&pid, &chid, 500) != 0) return -1; /* ~5s grace */
    return ConnectAttach(0, (pid_t)pid, chid, _NTO_SIDE_CHANNEL, 0);
}

static int send_record(int coid, uint16_t type, const void *data, size_t len)
{
    static cove_msg_t msg;

    if (len > COVE_MAX_PAYLOAD) return -1;
    msg.type = type;
    if (len > 0) memcpy(msg.data, data, len);

    /* The server replies with a zero-length EOK, or fails the send with
     * MsgError(); a failed MsgSend returns -1 and leaves the reason in errno. */
    int32_t status = 0;
    if (MsgSend(coid, &msg, sizeof msg.type + len, &status, sizeof status) == -1)
        return -1;
    return status;
}

int cove_send_chunk(int coid, const void *data, size_t len)
{
    return send_record(coid, COVE_REC_CHUNK, data, len);
}

int cove_send_pc(int coid, uint64_t pc)
{
    return send_record(coid, COVE_REC_PC, &pc, sizeof pc);
}

int cove_send_seq(int coid, uint32_t seq)
{
    return send_record(coid, COVE_REC_SEQ, &seq, sizeof seq);
}

/*
 * Pathname client: prove /dev/coverage exists in the QNX namespace and that
 * open()/write() reach the same handler as MsgSend(). Writes a SEQ record,
 * which the harvest overwrites later, so ordering does not matter.
 */
int cove_selftest_pathname(void)
{
    int fd = open(COVE_DEV_PATH, O_WRONLY);
    if (fd < 0) return -1;

    uint8_t rec[sizeof(uint16_t) + sizeof(uint32_t)];
    uint16_t type = COVE_REC_SEQ;
    uint32_t zero = 0;
    memcpy(rec, &type, sizeof type);
    memcpy(rec + sizeof type, &zero, sizeof zero);

    ssize_t w = write(fd, rec, sizeof rec);
    close(fd);
    return (w == (ssize_t)sizeof rec) ? 0 : -1;
}

/* Declared here so the destructor below can flush; defined after cove_connect(). */
int cove_collect_gcov(int coid, uint32_t seq);
int cove_collect_pc(int coid, uint32_t seq);
/* Set by any explicit harvest so the exit hook never flushes twice. */
static int g_collect_done;

/*
 * Auto-flush hook: a fixture that never calls the collector itself (the T-003
 * candidate fixtures/hal_qnx.c is pure C and its line numbers are pinned by the
 * lockfile, so it must stay untouched) still emits exactly one harvest on exit.
 * spike_fixture.c calls cove_collect_gcov() itself, so g_collect_done stops a
 * second frame. Both self-tests happen here because the destructor runs only
 * after the linker has resolved the fixture's own main().
 */
__attribute__((destructor)) static void cove_autoflush(void)
{
    if (g_collect_done) return;

    /* Connect first: cove_selftest_pathname() prints rc=0 only when the
     * /dev/coverage resmgr is fully ready, so readiness must be established
     * before the pathname probe runs, not after it. */
    int coid = cove_connect();
    if (coid < 0) {
        printf("cove_autoflush: no resmgr\n");
        fflush(stdout);
        return;
    }

    int path_rc = cove_selftest_pathname();
    printf("pathname selftest rc=%d\n", path_rc);
    fflush(stdout);

    int rc = cove_collect_gcov(coid, 1);
    if (rc != 0) {
        printf("cove_autoflush: flush failed rc=%d\n", rc);
        fflush(stdout);
    }
    ConnectDetach(coid);
}

/* ---- gcov backend ----------------------------------------------------- */

static int find_gcda(const char *dir, char *out, size_t outsz, int depth)
{
    DIR *d = opendir(dir);
    if (d == NULL || depth > 24) {
        if (d != NULL) closedir(d);
        return 0;
    }

    struct dirent *e;
    int found = 0;
    while (!found && (e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) continue;

        char path[512];
        struct stat st;
        snprintf(path, sizeof path, "%s/%s", dir, e->d_name);
        if (stat(path, &st) != 0) continue;

        if (S_ISDIR(st.st_mode)) {
            found = find_gcda(path, out, outsz, depth + 1);
        } else if (strstr(path, ".gcda") != NULL) {
            snprintf(out, outsz, "%s", path);
            found = 1;
        }
    }
    closedir(d);
    return found;
}

/*
 * Dump the running binary's gcov counters into /dev/shmem, then stream the
 * .gcda blob to /dev/coverage. Returns 0 on a flushed frame.
 */
int cove_collect_gcov(int coid, uint32_t seq)
{
    g_collect_done = 1; /* an explicit harvest owns the one frame */
    /* Fail fast: a rejected prefix would make libgcov write outside
     * /dev/shmem, which the harvest must never do. */
    if (setenv("GCOV_PREFIX", COVE_GCOV_PREFIX, 1) != 0) return -1;
    if (setenv("GCOV_PREFIX_STRIP", COVE_GCOV_STRIP, 1) != 0) return -1;
    __gcov_dump();

    char path[512] = {0};
    if (!find_gcda(COVE_GCOV_PREFIX, path, sizeof path, 0)) return -1;

    FILE *f = fopen(path, "rb");
    if (f == NULL) return -1;
    unlink(path); /* one harvest per boot: drop the .gcda after reading it */

    uint8_t buf[4096];
    size_t n;
    int rc = 0;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) {
        if (cove_send_chunk(coid, buf, n) != 0) {
            rc = -1;
            break;
        }
    }
    /* A truncated .gcda with a valid CRC32 would be accepted as a complete
     * harvest, so never flush after a read error. */
    if (ferror(f)) rc = -1;
    fclose(f);
    if (rc != 0) return rc;

    if (cove_send_seq(coid, seq) != 0) return -1;
    return send_record(coid, COVE_REC_FLUSH, NULL, 0);
}

/* ---- -finstrument-functions backend ----------------------------------- */

#define COVE_PC_CAP 8192u
static uint64_t g_pcs[COVE_PC_CAP];
static volatile unsigned g_pc_count;

void __cyg_profile_func_enter(void *this_fn, void *call_site)
{
    (void)call_site;
    unsigned i = __sync_fetch_and_add(&g_pc_count, 1u);
    if (i < COVE_PC_CAP) g_pcs[i] = (uint64_t)(uintptr_t)this_fn;
}

void __cyg_profile_func_exit(void *this_fn, void *call_site)
{
    (void)this_fn;
    (void)call_site;
}

int cove_collect_pc(int coid, uint32_t seq)
{
    /* An explicit PC harvest owns the one frame, exactly like the gcov path:
     * without this the destructor would append a second gcov harvest. */
    g_collect_done = 1;
    unsigned count = g_pc_count < COVE_PC_CAP ? g_pc_count : COVE_PC_CAP;

    for (unsigned i = 0; i < count; i++) {
        if (cove_send_pc(coid, g_pcs[i]) != 0) return -1;
    }
    if (cove_send_seq(coid, seq) != 0) return -1;
    return send_record(coid, COVE_REC_FLUSH, NULL, 0);
}
