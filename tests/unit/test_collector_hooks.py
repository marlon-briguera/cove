"""Compiled host harness for the target-side collector hook contracts.

``collector_hooks.c`` links into a QNX binary, but the two ordering rules it has
to satisfy are plain C behaviour. So this module compiles the *unmodified* source
for the host with gcc against stubbed QNX headers, then runs it and checks what
actually happened: no QEMU, no guest, no real device node.

Stubs under ``.scratch/`` provide ``<sys/neutrino.h>`` and intercept the few
filesystem calls that would otherwise touch ``/dev/shmem`` or ``/dev/coverage``.
Every ConnectAttach / selftest / MsgSend lands in an event log the test reads.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "qnx_agent" / "collector_hooks.c"

pytestmark = pytest.mark.skipif(
    shutil.which("gcc") is None, reason="gcc is required for the host harness"
)

_NEUTRINO_H = """\
#ifndef COVE_TEST_NEUTRINO_H
#define COVE_TEST_NEUTRINO_H
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#define _NTO_SIDE_CHANNEL 0x40000000u

int ConnectAttach(uint32_t node, pid_t pid, int chid, unsigned index, unsigned flags);
int ConnectDetach(int coid);
int MsgSend(int coid, const void *smsg, size_t sbytes, void *rmsg, size_t rbytes);

#endif
"""

_STUBS_C = r"""
#include <dirent.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include "coverage_proto.h"

/* ---- event log: one plain line per observable hook event ---------------- */

static int log_fd = -1;

static void log_event(const char *line)
{
    if (log_fd < 0) {
        const char *path = getenv("COVE_EVENT_LOG");
        if (path == NULL) return;
        log_fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
        if (log_fd < 0) return;
    }
    size_t len = strlen(line);
    ssize_t ignored = write(log_fd, line, len);
    (void)ignored;
}

/* ---- QNX message passing ------------------------------------------------ */

int ConnectAttach(uint32_t node, pid_t pid, int chid, unsigned index, unsigned flags)
{
    (void)node; (void)pid; (void)chid; (void)index; (void)flags;
    log_event("connect\n");
    return 7;
}

int ConnectDetach(int coid)
{
    (void)coid;
    log_event("detach\n");
    return 0;
}

int MsgSend(int coid, const void *smsg, size_t sbytes, void *rmsg, size_t rbytes)
{
    (void)coid;
    const uint16_t type = *(const uint16_t *)smsg;
    (void)sbytes;
    if (rmsg != NULL && rbytes >= sizeof(int32_t)) {
        *(int32_t *)rmsg = 0; /* the server's EOK status */
    }
    switch (type) {
    case COVE_REC_CHUNK: log_event("msg:chunk\n"); break;
    case COVE_REC_PC: {
        /* Log the value, not just the record type: a PC harvest is worthless
         * if the recorded PC is not the caller's. */
        uint64_t pc;
        memcpy(&pc, ((const cove_msg_t *)smsg)->data, sizeof pc);
        char line[64];
        snprintf(line, sizeof line, "msg:pc=%llx\n", (unsigned long long)pc);
        log_event(line);
        break;
    }
    case COVE_REC_SEQ: {
        uint32_t seq;
        memcpy(&seq, ((const cove_msg_t *)smsg)->data, sizeof seq);
        char line[64];
        snprintf(line, sizeof line, "msg:seq=%u\n", seq);
        log_event(line);
        break;
    }
    case COVE_REC_FLUSH: log_event("msg:flush\n"); break;
    default:             log_event("msg:other\n"); break;
    }
    return 0;
}

/* libgcov.a is not linked into the host harness. */
void __gcov_dump(void) {}

/* ---- filesystem interception (only for the guest paths) ---------------- */

int __real_open(const char *path, int flags, ...);
DIR *__real_opendir(const char *name);
int __real_closedir(DIR *dirp);
int __real_stat(const char *path, struct stat *buf);
FILE *__real_fopen(const char *path, const char *mode);
int __real_unlink(const char *path);
struct dirent *__real_readdir(DIR *dirp);

#define GUEST_DEV "/dev/coverage"
#define GUEST_CHID "/dev/shmem/coverage.chid"
#define GUEST_GCOV_DIR "/dev/shmem"
#define GUEST_GCDA "/dev/shmem/hal.gcda"

int __wrap_open(const char *path, int flags, ...)
{
    mode_t mode = 0;
    if (flags & O_CREAT) {
        va_list ap;
        va_start(ap, flags);
        mode = (mode_t)va_arg(ap, int);
        va_end(ap);
    }
    if (strcmp(path, GUEST_CHID) == 0) {
        return __real_open(getenv("COVE_TEST_CHID"), flags, mode);
    }
    if (strcmp(path, GUEST_DEV) == 0) {
        log_event("selftest\n");
        return __real_open(getenv("COVE_TEST_DEV"), flags, mode);
    }
    return __real_open(path, flags, mode);
}

static struct dirent g_entry;
static int g_entry_taken;

DIR *__wrap_opendir(const char *name)
{
    if (strcmp(name, GUEST_GCOV_DIR) == 0) {
        g_entry_taken = 0;
        return (DIR *)(void *)&g_entry_taken;
    }
    return __real_opendir(name);
}

struct dirent *__wrap_readdir(DIR *dirp)
{
    if (dirp == (DIR *)(void *)&g_entry_taken) {
        if (g_entry_taken) return NULL;
        g_entry_taken = 1;
        memset(&g_entry, 0, sizeof g_entry);
        strcpy(g_entry.d_name, "hal.gcda");
        return &g_entry;
    }
    return __real_readdir(dirp);
}

int __wrap_closedir(DIR *dirp)
{
    if (dirp == (DIR *)(void *)&g_entry_taken) return 0;
    return __real_closedir(dirp);
}

int __wrap_stat(const char *path, struct stat *buf)
{
    if (strcmp(path, GUEST_GCDA) == 0) {
        memset(buf, 0, sizeof *buf);
        buf->st_mode = S_IFREG | 0644;
        return 0;
    }
    return __real_stat(path, buf);
}

FILE *__wrap_fopen(const char *path, const char *mode)
{
    if (strcmp(path, GUEST_GCDA) == 0) {
        /* A real file under the test's .scratch/, never the host temp dir. */
        return __real_fopen(getenv("COVE_TEST_GCDA"), mode);
    }
    return __real_fopen(path, mode);
}

int __wrap_unlink(const char *path)
{
    if (strcmp(path, GUEST_GCDA) == 0) return 0; /* RAM fs: keep it readable */
    return __real_unlink(path);
}
"""

_HARNESS_C = r"""
#include <stdint.h>
#include <stdio.h>

int cove_connect(void);
int cove_collect_gcov(int coid, uint32_t seq);
int cove_collect_pc(int coid, uint32_t seq);
void __cyg_profile_func_enter(void *this_fn, void *call_site);

#if defined(HARNESS_EXPLICIT_GCOV)
int main(void)
{
    int coid = cove_connect();
    if (coid < 0) return 3;
    return cove_collect_gcov(coid, 1) == 0 ? 0 : 4;
}
#elif defined(HARNESS_EXPLICIT_PC)
int main(void)
{
    int coid = cove_connect();
    if (coid < 0) return 3;
    /* A real -finstrument-functions call site: this exact PC must reach the wire. */
    __cyg_profile_func_enter((void *)(uintptr_t)0x400100, NULL);
    __cyg_profile_func_enter((void *)(uintptr_t)0x400200, NULL);
    return cove_collect_pc(coid, 7) == 0 ? 0 : 4;
}
#else
/* No explicit harvest: the destructor must own the single frame. */
int main(void) { return 0; }
#endif
"""

_MODE_FLAGS = {
    "destructor": [],
    "explicit-gcov": ["-DHARNESS_EXPLICIT_GCOV"],
    "explicit-pc": ["-DHARNESS_EXPLICIT_PC"],
}


def _compile(tmp_path: Path, mode: str) -> Path:
    """Compile the real ``collector_hooks.c`` against host stubs."""
    build = tmp_path / f"c-harness-{mode}"
    (build / "stub" / "sys").mkdir(parents=True)
    (build / "stub" / "sys" / "neutrino.h").write_text(_NEUTRINO_H, encoding="utf-8")
    (build / "stub.c").write_text(_STUBS_C, encoding="utf-8")
    (build / "harness.c").write_text(_HARNESS_C, encoding="utf-8")

    binary = build / "harness"
    argv = [
        "gcc",
        "-std=c11",
        "-D_POSIX_C_SOURCE=200809L",
        "-I", str(build / "stub"),
        "-I", str(ROOT / "qnx_agent"),
        *_MODE_FLAGS[mode],
        "-o", str(binary),
        str(build / "harness.c"),
        str(build / "stub.c"),
        str(HOOKS),
        "-Wl,--wrap=open",
        "-Wl,--wrap=opendir",
        "-Wl,--wrap=readdir",
        "-Wl,--wrap=closedir",
        "-Wl,--wrap=stat",
        "-Wl,--wrap=fopen",
        "-Wl,--wrap=unlink",
    ]
    subprocess.run(
        argv,
        cwd=build,
        # gcc's own temporaries stay in the test's .scratch/, never the host TMPDIR.
        env={**os.environ, "TMPDIR": str(build)},
        check=True,
        capture_output=True,
        text=True,
    )
    return binary


def _run(tmp_path: Path, mode: str) -> list[str]:
    binary = _compile(tmp_path, mode)
    chid = tmp_path / "coverage.chid"
    chid.write_text("1234 1\n", encoding="utf-8")
    dev = tmp_path / "coverage.dev"
    # The star of the gcov path: a real .gcda with real bytes inside the test's
    # own .scratch/ tree, so the harness reads what the collector opened.
    gcda = tmp_path / "hal.gcda"
    gcda.write_text("FAKE-GCDA-BYTES", encoding="utf-8")
    log = tmp_path / f"events-{mode}.log"
    env = dict(
        os.environ,
        COVE_EVENT_LOG=str(log),
        COVE_TEST_CHID=str(chid),
        COVE_TEST_DEV=str(dev),
        COVE_TEST_GCDA=str(gcda),
    )

    completed = subprocess.run(
        [str(binary)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    assert completed.returncode == 0, completed.stderr
    return log.read_text(encoding="utf-8").splitlines()


def test_compiler_temporary_files_stay_in_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}
    real_run = subprocess.run

    def spy(argv: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return real_run(argv, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(subprocess, "run", spy)

    _compile(tmp_path, "destructor")

    build = tmp_path / "c-harness-destructor"
    env = seen["env"]
    assert isinstance(env, dict)
    # gcc's own temporaries stay inside the test's .scratch/ tree, never the host TMPDIR.
    assert env["TMPDIR"] == str(build)
    assert Path(str(build)).is_relative_to(tmp_path)


def test_destructor_connects_before_the_pathname_selftest(tmp_path: Path) -> None:
    events = _run(tmp_path, "destructor")

    assert "connect" in events and "selftest" in events
    assert events.index("connect") < events.index("selftest"), events
    # The autoflush still sends exactly one complete frame.
    assert events.count("msg:flush") == 1, events
    assert "detach" in events


def test_explicit_gcov_harvest_and_exit_send_exactly_one_frame(tmp_path: Path) -> None:
    events = _run(tmp_path, "explicit-gcov")

    assert "msg:chunk" in events
    assert events.count("msg:flush") == 1, events
    # The destructor must have stood down: no selftest, no second frame.
    assert "selftest" not in events, events


def test_explicit_pc_harvest_and_exit_send_exactly_one_frame(tmp_path: Path) -> None:
    events = _run(tmp_path, "explicit-pc")

    # Both recorded PCs and the harvest's own SEQ, then exactly one FLUSH.
    assert events == [
        "connect",
        "msg:pc=400100",
        "msg:pc=400200",
        "msg:seq=7",
        "msg:flush",
    ], events
    assert events.count("msg:flush") == 1, events
    # The destructor must have stood down: no selftest, no gcov frame.
    assert "selftest" not in events, f"the destructor added a gcov frame: {events}"
    assert "msg:chunk" not in events, f"a pc harvest must not flush gcov: {events}"
