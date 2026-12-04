/* Deterministic HAL fixture: one executable line per drift state per fixed run.
 *
 * Both harvests run this same sequence. The early returns are never taken
 * and hal_spare() is never called, so the lockfile still expects line 39.
 * On QNX the debug trace runs though the lockfile expects it silent; the
 * trace behind COVE_FLAKY_SEED is never reached in a stable run, and setting
 * the seed to 1 makes run 2 hit it too. Lockfile line 999 stands in for code
 * deleted since the last apply.
 */
#include <stdio.h>
#include <stdlib.h>

static int g_hits;

static int hal_post(void)
{
    g_hits++;
    return g_hits;
}

static int hal_recover(int channel)
{
    if (channel < 0) {
        return -1;
    }
    return hal_post();
}

static int hal_dropped(int channel)
{
    if (channel > 2) {
        return -1;
    }
    return hal_post();
}

int hal_spare(void)
{
    return hal_post();
}

void hal_trace(void)
{
    printf("trace\n");
}

int main(void)
{
    int hits;

    hits = hal_recover(1);
    hits += hal_dropped(1);

#ifdef __QNX__
    hal_trace();
    if (getenv("COVE_FLAKY_SEED") != NULL) {
        hal_trace();
    }
#endif

    printf("hal hits=%d\n", hits);
    return 0;
}
