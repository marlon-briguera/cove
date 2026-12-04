/*
 * /dev/coverage - native QNX user-space coverage collector.
 *
 * A real pathname resource manager: dispatch_create() + iofunc_func_init() +
 * resmgr_attach() register /dev/coverage in the QNX namespace, and the
 * dispatch_block()/dispatch_handler() loop serves open()/write() clients.
 * A message_attach() handler serves direct MsgSend() clients on the same
 * channel, so both calling conventions share one bounded buffer.
 *
 * Transport is selectable, one harvest per run:
 *   -t serial | tcp              (default serial, or COVE_TRANSPORT=tcp)
 *   --transport serial | tcp     (long form)
 *   --tcp-host <ipv4>            (default COVE_TCP_HOST, 10.0.2.2 = QEMU host)
 *   --tcp-port <port>            (default COVE_TCP_PORT)
 *
 * Collectors accumulate payload chunks in a bounded RAM buffer; FLUSH
 * base64-encodes one frame and writes it atomically to the wire:
 *
 *   @@COVE_START@@
 *   VERSION=1
 *   MODE=gcov|pc
 *   SEQ=<run id>
 *   PAYLOAD_BASE64=<...>
 *   CRC32=<8 hex chars over decoded payload>
 *   @@COVE_END@@
 *
 * MODE is inferred from the record types received: GCOV chunks => gcov, PC
 * records => pc. Mixing both in one harvest is rejected with EINVAL.
 *
 * The channel id is published to /dev/shmem/coverage.chid so MsgSend clients
 * can ConnectAttach without a pathname lookup.
 */

#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <dlfcn.h>
#include <netinet/in.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/neutrino.h>
#include <sys/resmgr.h>
#include <sys/socket.h>
#include <sys/stat.h>

#include "coverage_proto.h"

#define CHID_PATH "/dev/shmem/coverage.chid"

#ifndef COVE_TCP_PORT
#define COVE_TCP_PORT 5005
#endif
#ifndef COVE_TCP_HOST
#define COVE_TCP_HOST "10.0.2.2"
#endif

#define MODE_UNSET 0
#define MODE_GCOV 1
#define MODE_PC 2

static uint8_t g_payload[COVE_MAX_PAYLOAD];
static size_t g_payload_len;
static uint32_t g_seq;
static int g_mode = MODE_UNSET;
static char g_b64[COVE_MAX_B64 + 1];

static int g_sink_fd = -1;
static int g_done;
static int g_done_status;

static dispatch_t *g_dpp;
static resmgr_connect_funcs_t g_connect;
static resmgr_io_funcs_t g_io;
static iofunc_attr_t g_attr;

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

/* Write the whole buffer, retrying short writes and EINTR. */
static int write_all(int fd, const void *buf, size_t n)
{
    const uint8_t *p = buf;
    size_t done = 0;

    while (done < n) {
        ssize_t w = write(fd, p + done, n - done);
        if (w < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (w == 0) return -1;
        done += (size_t)w;
    }
    return 0;
}

static int append(char *buf, size_t cap, size_t *o, const char *s, size_t n)
{
    if (*o + n > cap) return -1;
    memcpy(buf + *o, s, n);
    *o += n;
    return 0;
}

/* Assemble the whole envelope once, then emit it with one write_all(). */
static int write_frame(void)
{
    size_t b64 = b64_encode(g_payload, g_payload_len, g_b64, sizeof g_b64);
    if (b64 == 0) return -1;

    /* ~87 KiB: keep it off the stack; the resmgr serves one client at a time. */
    static char frame[COVE_MAX_FRAME];
    size_t o = 0;
    char vars[64];
    int vars_len = snprintf(vars, sizeof vars, "VERSION=1\nMODE=%s\nSEQ=%u\n",
                            g_mode == MODE_PC ? "pc" : "gcov", (unsigned)g_seq);
    if (vars_len < 0 || (size_t)vars_len >= sizeof vars) return -1;

    char crc_hex[16];
    int crc_len = snprintf(crc_hex, sizeof crc_hex, "%08x",
                           (unsigned)cove_crc32(g_payload, g_payload_len));
    if (crc_len != 8) return -1;

    if (append(frame, sizeof frame, &o, "@@COVE_START@@\n", 15) != 0 ||
        append(frame, sizeof frame, &o, vars, (size_t)vars_len) != 0 ||
        append(frame, sizeof frame, &o, "PAYLOAD_BASE64=", 15) != 0 ||
        append(frame, sizeof frame, &o, g_b64, b64) != 0 ||
        append(frame, sizeof frame, &o, "\nCRC32=", 7) != 0 ||
        append(frame, sizeof frame, &o, crc_hex, (size_t)crc_len) != 0 ||
        append(frame, sizeof frame, &o, "\n@@COVE_END@@\n", 14) != 0) {
        return -1;
    }

    return write_all(g_sink_fd, frame, o);
}

static void publish_chid(int chid)
{
    int fd = open(CHID_PATH, O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) {
        fprintf(stderr, "coverage_resmgr: %s: %s\n", CHID_PATH, strerror(errno));
        return;
    }

    /* "<pid> <chid>": clients need the owning pid, not just the channel id,
     * because ConnectAttach() treats pid 0 as the caller's own process. */
    char buf[32];
    int n = snprintf(buf, sizeof buf, "%d %d\n", (int)getpid(), chid);
    if (n > 0) (void)write_all(fd, buf, (size_t)n);
    close(fd);
}

/*
 * Apply one record. Returns 0 or an errno value. The caller has already
 * validated that the header is present and that `len` fits the message.
 */
static int apply_record(uint16_t type, const void *data, size_t len)
{
    switch (type) {
    case COVE_REC_CHUNK:
        if (g_mode == MODE_PC) return EINVAL; /* mixed GCOV + PC harvest */
        if (len > COVE_MAX_PAYLOAD - g_payload_len) return ENOSPC;
        g_mode = MODE_GCOV;
        memcpy(g_payload + g_payload_len, data, len);
        g_payload_len += len;
        return 0;

    case COVE_REC_PC:
        if (g_mode == MODE_GCOV) return EINVAL; /* mixed GCOV + PC harvest */
        if (len != sizeof(uint64_t)) return EINVAL;
        if (len > COVE_MAX_PAYLOAD - g_payload_len) return ENOSPC;
        g_mode = MODE_PC;
        memcpy(g_payload + g_payload_len, data, len);
        g_payload_len += len;
        return 0;

    case COVE_REC_SEQ:
        if (len != sizeof(uint32_t)) return EINVAL;
        memcpy(&g_seq, data, sizeof g_seq);
        return 0;

    default:
        return EINVAL;
    }
}

/*
 * One flush == one frame. An empty buffer is not a valid harvest, so keep
 * serving instead of emitting a bogus frame; a written frame ends the run.
 */
static int do_flush(void)
{
    if (g_payload_len == 0) return EINVAL;
    if (write_frame() != 0) {
        g_done = 1;
        g_done_status = 1;
        return EIO;
    }
    g_payload_len = 0;
    g_done = 1;
    g_done_status = 0;
    return 0;
}

/* ---- pathname client path (open/write) -------------------------------- */

static int io_open(resmgr_context_t *ctp, io_open_t *msg,
                   RESMGR_HANDLE_T *handle, void *extra)
{
    return iofunc_open_default(ctp, msg, handle, extra);
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (status != EOK) return status;

    size_t nbytes = (size_t)_IO_WRITE_GET_NBYTES(msg);
    if (nbytes < sizeof(uint16_t)) return EINVAL;
    if (nbytes > sizeof(uint16_t) + COVE_MAX_PAYLOAD) return EINVAL;

    /* resmgr_msgget() handles short local buffers and combined messages. A
     * short copy must fail before decoding: `body` is static and would
     * otherwise expose bytes from the previous client's message. */
    static uint8_t body[sizeof(uint16_t) + COVE_MAX_PAYLOAD];
    ssize_t got = resmgr_msgget(ctp, body, nbytes, sizeof msg->i);
    if (got == -1) return errno;
    if ((size_t)got != nbytes) return EINVAL;

    uint16_t type = 0;
    memcpy(&type, body, sizeof type);
    size_t len = nbytes - sizeof type;

    if (type == COVE_REC_FLUSH) {
        if (len != 0) return EINVAL;
        status = do_flush();
    } else {
        status = apply_record(type, body + sizeof type, len);
    }
    if (status != 0) return status;

    /* Report the full byte count so write() does not look like a no-op. */
    _IO_SET_WRITE_NBYTES(ctp, nbytes);
    return EOK;
}

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    return iofunc_read_default(ctp, msg, ocb);
}

/* ---- direct MsgSend client path (message_attach) ---------------------- */

static int custom_msg(message_context_t *ctp, int code, unsigned flags,
                      void *handle)
{
    static cove_msg_t msg;
    (void)code;
    (void)flags;
    (void)handle;

    /* rcvid 0 is a pulse, not a send: there is nobody to reply to. */
    if (ctp->rcvid == 0) return _RESMGR_NOREPLY;

    size_t total = (size_t)ctp->info.srcmsglen;
    /* Require a full 16-bit header before looking at the record type. */
    if (total < sizeof(uint16_t) || total > sizeof msg) {
        MsgError(ctp->rcvid, EINVAL);
        return _RESMGR_NOREPLY;
    }
    if (resmgr_msgread(ctp, &msg, total, 0) != (int)total) {
        MsgError(ctp->rcvid, EFAULT);
        return _RESMGR_NOREPLY;
    }

    size_t off = offsetof(cove_msg_t, data); /* 2-byte type header */
    size_t len = total > off ? total - off : 0;
    int status;

    if (msg.type == COVE_REC_FLUSH) {
        status = (len == 0) ? do_flush() : EINVAL;
    } else {
        status = apply_record(msg.type, msg.data, len);
    }

    if (status != 0) {
        MsgError(ctp->rcvid, status);
    } else {
        MsgReply(ctp->rcvid, EOK, NULL, 0);
    }
    return _RESMGR_NOREPLY;
}

/* ---- transport -------------------------------------------------------- */

/*
 * The minimal cove.build image ships no io-sock, so a link-time dependency on
 * libsocket would stop it booting. Load libsocket only when tcp is asked for;
 * on the minimal image dlopen fails and we report it instead of crashing.
 */
static int tcp_connect(const char *host, int port)
{
    void *lib = dlopen("libsocket.so.4", RTLD_NOW);
    if (lib == NULL) {
        fprintf(stderr, "coverage_resmgr: tcp connect %s:%d failed: no io-sock "
                        "in this image\n", host, port);
        return -1;
    }

    int (*p_socket)(int, int, int) = dlsym(lib, "socket");
    int (*p_connect)(int, const struct sockaddr *, socklen_t) =
        dlsym(lib, "connect");
    int (*p_inet_pton)(int, const char *, void *) = dlsym(lib, "inet_pton");
    if (p_socket == NULL || p_connect == NULL || p_inet_pton == NULL) return -1;

    int fd = p_socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (p_inet_pton(AF_INET, host, &addr.sin_addr) != 1 ||
        p_connect(fd, (struct sockaddr *)&addr, sizeof addr) != 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static int open_sink(const char *transport, const char *host, int port)
{
    if (strcmp(transport, "tcp") == 0) {
        int fd = tcp_connect(host, port);
        if (fd < 0) {
            fprintf(stderr, "coverage_resmgr: tcp connect %s:%d failed: %s\n",
                    host, port, strerror(errno));
            return -1;
        }
        return fd;
    }
    if (strcmp(transport, "serial") != 0) {
        fprintf(stderr, "coverage_resmgr: unknown transport '%s'\n", transport);
        return -1;
    }
    int fd = open(COVE_SER_PATH, O_WRONLY);
    if (fd < 0) {
        fprintf(stderr, "coverage_resmgr: open %s failed: %s\n",
                COVE_SER_PATH, strerror(errno));
    }
    return fd;
}

/* ---- main ------------------------------------------------------------- */

int main(int argc, char **argv)
{
    const char *transport = getenv("COVE_TRANSPORT");
    const char *host = getenv("COVE_TCP_HOST");
    const char *port_env = getenv("COVE_TCP_PORT");
    int port = COVE_TCP_PORT;

    if (transport == NULL || *transport == '\0') transport = "serial";
    if (host == NULL || *host == '\0') host = COVE_TCP_HOST;
    if (port_env != NULL && *port_env != '\0') port = atoi(port_env);

    for (int i = 1; i < argc; i++) {
        if ((strcmp(argv[i], "--transport") == 0 ||
             strcmp(argv[i], "-t") == 0) && i + 1 < argc) {
            transport = argv[++i];
        } else if (strcmp(argv[i], "--tcp-host") == 0 && i + 1 < argc) {
            host = argv[++i];
        } else if (strcmp(argv[i], "--tcp-port") == 0 && i + 1 < argc) {
            port = atoi(argv[++i]);
        } else {
            fprintf(stderr, "coverage_resmgr: unknown argument %s\n", argv[i]);
            return 2;
        }
    }

    /* Own the channel so its id can be published for MsgSend clients; the
     * dispatch layer and the pathname attach both serve this same channel. */
    int chid = ChannelCreate(0);
    if (chid < 0) {
        fprintf(stderr, "coverage_resmgr: ChannelCreate failed: %s\n",
                strerror(errno));
        return 1;
    }
    g_dpp = dispatch_create_channel(chid, 0);
    if (g_dpp == NULL) {
        fprintf(stderr, "coverage_resmgr: dispatch_create_channel failed: %s\n",
                strerror(errno));
        return 1;
    }

    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &g_connect,
                     _RESMGR_IO_NFUNCS, &g_io);
    iofunc_attr_init(&g_attr, S_IFCHR | 0666, NULL, NULL);
    g_connect.open = io_open;
    g_io.write = io_write;
    g_io.read = io_read;

    resmgr_attr_t rattr;
    memset(&rattr, 0, sizeof rattr);
    rattr.nparts_max = 1;
    rattr.msg_max_size = sizeof(cove_msg_t) + 64;

    if (resmgr_attach(g_dpp, &rattr, COVE_DEV_PATH, _FTYPE_ANY, 0,
                      &g_connect, &g_io, &g_attr) == -1) {
        fprintf(stderr, "coverage_resmgr: resmgr_attach(%s) failed: %s\n",
                COVE_DEV_PATH, strerror(errno));
        return 1;
    }

    /* Direct MsgSend range: the 2-byte record type is the message code. */
    message_attr_t mattr;
    memset(&mattr, 0, sizeof mattr);
    mattr.nparts_max = 1;
    mattr.msg_max_size = sizeof(cove_msg_t) + 64;
    if (message_attach(g_dpp, &mattr, COVE_REC_CHUNK, COVE_REC_FLUSH,
                       custom_msg, NULL) == -1) {
        fprintf(stderr, "coverage_resmgr: message_attach failed: %s\n",
                strerror(errno));
        return 1;
    }

    printf("coverage_resmgr: %s transport=%s\n", COVE_DEV_PATH, transport);
    fflush(stdout);

    g_sink_fd = open_sink(transport, host, port);
    if (g_sink_fd < 0) return 1; /* fail closed: never fall back to another sink */

    publish_chid(chid); /* the channel the dispatch layer serves */

    printf("coverage_resmgr: %s ready, transport=%s\n", COVE_DEV_PATH,
           transport);
    fflush(stdout);

    dispatch_context_t *ctp = dispatch_context_alloc(g_dpp);
    if (ctp == NULL) {
        fprintf(stderr, "coverage_resmgr: dispatch_context_alloc failed: %s\n",
                strerror(errno));
        return 1;
    }

    while (!g_done) {
        dispatch_context_t *next = dispatch_block(ctp);
        if (next == NULL) {
            if (errno == EINTR) continue;
            fprintf(stderr, "coverage_resmgr: dispatch_block failed: %s\n",
                    strerror(errno));
            return 1;
        }
        ctp = next;
        if (dispatch_handler(ctp) == -1) {
            fprintf(stderr, "coverage_resmgr: dispatch_handler failed: %s\n",
                    strerror(errno));
            return 1;
        }
    }

    close(g_sink_fd);
    return g_done_status;
}
