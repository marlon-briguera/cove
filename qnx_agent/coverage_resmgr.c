/*
 * /dev/coverage - native QNX user-space coverage collector.
 *
 * Runs a raw ChannelCreate / MsgReceive / MsgReply loop (no POSIX I/O on the
 * control path, no guest disk writes). Collectors accumulate payload chunks in
 * a bounded RAM buffer; FLUSH base64-encodes one frame and writes it atomically
 * to /dev/ser1:
 *
 *   @@COVE_START@@
 *   VERSION=1
 *   MODE=gcov|pc
 *   SEQ=<run id>
 *   PAYLOAD_BASE64=<...>
 *   CRC32=<8 hex chars over decoded payload>
 *   @@COVE_END@@
 *
 * The channel id is published to /dev/shmem/coverage.chid so clients can
 * ConnectAttach without a pathname manager.
 */

#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <sys/neutrino.h>

#include "coverage_proto.h"

#define CHID_PATH "/dev/shmem/coverage.chid"

static uint8_t g_payload[COVE_MAX_PAYLOAD];
static size_t g_payload_len;
static uint32_t g_seq;
static char g_mode[8] = "gcov";
static char g_frame[COVE_MAX_FRAME];

static const char b64_tab[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static size_t b64_encode(const uint8_t *in, size_t n, char *out, size_t outsz)
{
    size_t o = 0;

    for (size_t i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16;
        if (i + 1 < n) v |= (uint32_t)in[i + 1] << 8;
        if (i + 2 < n) v |= in[i + 2];
        if (o + 4 >= outsz) return 0;
        out[o++] = b64_tab[(v >> 18) & 63];
        out[o++] = b64_tab[(v >> 12) & 63];
        out[o++] = (i + 1 < n) ? b64_tab[(v >> 6) & 63] : '=';
        out[o++] = (i + 2 < n) ? b64_tab[v & 63] : '=';
    }
    out[o] = '\0';
    return o;
}

static int write_frame(void)
{
    size_t b64 = b64_encode(g_payload, g_payload_len, g_frame, COVE_MAX_B64 + 1);
    if (b64 == 0) return -1;

    uint32_t crc = cove_crc32(g_payload, g_payload_len);
    char tail[96];
    int tail_len = snprintf(tail, sizeof tail,
                            "\nCRC32=%08x\n@@COVE_END@@\n", crc);
    if (tail_len < 0 || (size_t)tail_len >= sizeof tail) return -1;

    int fd = open(COVE_SER_PATH, O_WRONLY);
    if (fd < 0) return -1;

    const char *head = "@@COVE_START@@\n";
    char vars[96];
    int vars_len = snprintf(vars, sizeof vars, "VERSION=1\nMODE=%s\nSEQ=%u\nPAYLOAD_BASE64=",
                            g_mode, (unsigned)g_seq);
    if (vars_len < 0 || (size_t)vars_len >= sizeof vars) {
        close(fd);
        return -1;
    }

    int ok = write(fd, head, strlen(head)) == (ssize_t)strlen(head) &&
             write(fd, vars, (size_t)vars_len) == (ssize_t)vars_len &&
             write(fd, g_frame, b64) == (ssize_t)b64 &&
             write(fd, tail, (size_t)tail_len) == (ssize_t)tail_len;
    close(fd);
    return ok ? 0 : -1;
}

static void publish_chid(int chid)
{
    int fd = open(CHID_PATH, O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) {
        fprintf(stderr, "coverage_resmgr: %s: %s\n", CHID_PATH, strerror(errno));
        fflush(stderr);
        return;
    }

    /* "<pid> <chid>": clients need the owning pid, not just the channel id,
     * because ConnectAttach() treats pid 0 as the caller's own process. */
    char buf[32];
    int n = snprintf(buf, sizeof buf, "%d %d\n", (int)getpid(), chid);
    if (n > 0) {
        ssize_t written = write(fd, buf, (size_t)n);
        (void)written;
    }
    close(fd);
}

int main(void)
{
    int chid = ChannelCreate(0);
    if (chid < 0) {
        fprintf(stderr, "coverage_resmgr: ChannelCreate failed: %s\n", strerror(errno));
        return 1;
    }
    publish_chid(chid);
    printf("coverage_resmgr: listening on chid %d\n", chid);
    fflush(stdout);

    static cove_msg_t msg;
    struct _msg_info info;

    for (;;) {
        rcvid_t rcvid = MsgReceive(chid, &msg, sizeof msg, &info);
        if (rcvid < 0) {
            if (errno == EINTR) continue;
            fprintf(stderr, "coverage_resmgr: MsgReceive failed: %s\n", strerror(errno));
            return 1;
        }
        if (rcvid == 0) { /* pulse: connection cleanup */
            MsgReply(rcvid, 0, NULL, 0);
            continue;
        }

        int32_t status = 0;
        size_t total = (size_t)info.srcmsglen;
        size_t len = total > offsetof(cove_msg_t, data) ? total - offsetof(cove_msg_t, data) : 0;

        if (total > sizeof msg || len > COVE_MAX_PAYLOAD) {
            status = EINVAL;
        } else if (msg.type == COVE_REC_CHUNK || msg.type == COVE_REC_PC) {
            if (len > COVE_MAX_PAYLOAD - g_payload_len) {
                status = ENOSPC; /* bounded buffer: fail closed */
            } else {
                memcpy(g_payload + g_payload_len, msg.data, len);
                g_payload_len += len;
            }
        } else if (msg.type == COVE_REC_SEQ) {
            if (len == sizeof(uint32_t)) {
                memcpy(&g_seq, msg.data, sizeof g_seq);
            } else {
                status = EINVAL;
            }
        } else if (msg.type == COVE_REC_FLUSH) {
            status = (g_payload_len > 0 && write_frame() == 0) ? 0 : EIO;
            g_payload_len = 0; /* one flush == one frame */
        } else {
            status = EINVAL;
        }

        MsgReply(rcvid, status, NULL, 0);
        if (msg.type == COVE_REC_FLUSH) {
            /* Frame is on the wire; exit so the runner sees a clean shutdown. */
            return status == 0 ? 0 : 1;
        }
    }
}
