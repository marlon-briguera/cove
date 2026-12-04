/*
 * T-005 spike / self-test fixture.
 *
 * This is NOT the T-003 fixture (fixtures/hal_qnx.c). It exists so T-005 can
 * prove the collector path end to end before T-003 lands: run deterministically,
 * flush one coverage frame over /dev/ser1, exit.
 *
 * scripts/build_ifs.sh prefers fixtures/hal_qnx.c when present and falls back
 * to this file.
 */

#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

#include <sys/neutrino.h>

#include "coverage_proto.h"

int cove_connect(void);
int cove_collect_gcov(int coid, uint32_t seq);
int cove_selftest_pathname(void);

static int branchy(int x)
{
    if (x > 2) return x * 2;
    return x + 1;
}

/* A QNX-only line the host preprocessor scanner must be able to grade. */
static int platform_tag(void)
{
#ifdef __QNX__
    return 42;
#else
    return 0;
#endif
}

int main(void)
{
    int total = 0;
    for (int i = 0; i < 5; i++) total += branchy(i);
    total += platform_tag();

    printf("cove_spike_fixture total=%d\n", total);
    fflush(stdout);

    /* The resmgr is a separate process in the startup script; poll briefly. */
    int coid = -1;
    for (int i = 0; i < 500 && coid < 0; i++) {
        coid = cove_connect();
        if (coid < 0) {
            struct timespec ts = { 0, 10 * 1000 * 1000L };
            nanosleep(&ts, NULL);
        }
    }
    if (coid < 0) {
        printf("cove_spike_fixture: no resmgr\n");
        fflush(stdout);
        return 1;
    }

    /* Exercise the pathname namespace, not just the direct channel. */
    int path_rc = cove_selftest_pathname();
    printf("cove_spike_fixture: pathname selftest rc=%d\n", path_rc);
    fflush(stdout);

    int rc = cove_collect_gcov(coid, 1);
    if (rc != 0) {
        printf("cove_spike_fixture: flush failed rc=%d\n", rc);
        fflush(stdout);
    }
    ConnectDetach(coid);
    return (rc == 0 && path_rc == 0) ? 0 : 1;
}
