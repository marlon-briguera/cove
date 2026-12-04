#ifndef COVE_COVERAGE_PROTO_H
#define COVE_COVERAGE_PROTO_H

/*
 * Shared wire contract between the target-side collector hooks and the
 * /dev/coverage resource manager. Everything lives in RAM; nothing here is
 * written to guest disk.
 */

#include <stddef.h>
#include <stdint.h>

#define COVE_DEV_PATH "/dev/coverage"
#define COVE_SER_PATH "/dev/ser1"

/* Collector -> resmgr record types, one record per write(). */
#define COVE_REC_CHUNK 'C' /* payload: raw .gcda bytes            */
#define COVE_REC_PC 'P'    /* payload: 8-byte little-endian PC    */
#define COVE_REC_SEQ 'S'   /* payload: 8-byte little-endian run id */
#define COVE_REC_FLUSH 'F' /* payload: none; emits one frame      */

/* Bounded RAM accumulation buffer (64 KiB of raw payload). */
#define COVE_MAX_PAYLOAD (64u * 1024u)
/* Base64 of COVE_MAX_PAYLOAD, rounded up plus terminator and slack. */
#define COVE_MAX_B64 ((COVE_MAX_PAYLOAD + 2u) / 3u * 4u + 4u)
/* Frame header/footer slack around the base64 body. */
#define COVE_MAX_FRAME (COVE_MAX_B64 + 256u)

/*
 * Request layout. There is deliberately no length field: the kernel reports
 * the true byte count (info.srcmsglen), so padding can never desync sender and
 * receiver. data therefore starts immediately after type, i.e. at offset 2.
 */
typedef struct {
    uint16_t type;
    uint8_t data[COVE_MAX_PAYLOAD];
} cove_msg_t;

static inline uint32_t cove_crc32(const void *data, size_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t crc = 0xFFFFFFFFu;

    while (len-- > 0) {
        crc ^= *p++;
        for (int bit = 0; bit < 8; bit++) {
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
        }
    }
    return crc ^ 0xFFFFFFFFu;
}

#endif /* COVE_COVERAGE_PROTO_H */
