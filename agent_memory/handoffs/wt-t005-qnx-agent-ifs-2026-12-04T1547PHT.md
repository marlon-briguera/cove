# Handoff: T-005 QNX 8.0 `/dev/coverage` Resmgr & `mkifs` Build

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t005-qnx-agent-ifs`
- **Branch:** `wt/t005-qnx-agent-ifs`
- **Timestamp:** 2026-12-04T1547PHT (final edit ~1600PHT)
- **Status:** COMPLETE - ready for independent read-only review
- **Supersedes:** `wt-t005-qnx-agent-ifs-2026-12-04T1408PHT.md` (predates the
  resmgr rewrite and the Sol 6.2 review round)

## Completed Since Last Handoff

LO timebox override applied: **pci-server / io-sock / vtnet bring-up is
stopped** and is out of the critical path. The minimal image boots on
`/dev/ser1` and emits a strictly-valid frame.

| # | Item | Where |
| :--- | :--- | :--- |
| 1 | `/dev/coverage` registered with `resmgr_attach()`, served by `dispatch_block()`/`dispatch_handler()`, and exercised over the pathname namespace (`open()`+`write()`) by the fixture; the test asserts `pathname selftest rc=0` | `coverage_resmgr.c`, `collector_hooks.c` (`cove_selftest_pathname`), `spike_fixture.c`, `test_ifs_build.py` |
| 2 | `MsgError()` on every failure / `MsgReply()` on success; `srcmsglen` validated (min 2 bytes, max `sizeof cove_msg_t`); `resmgr_msgread()` failure -> `EFAULT`; pulse (`rcvid == 0`) skipped with `_RESMGR_NOREPLY` | `custom_msg()` |
| 3 | `setenv()` return checked (fail fast, never dump outside `/dev/shmem`); `ferror()` checked before FLUSH so a truncated `.gcda` is never framed | `cove_collect_gcov()` |
| 4 | Frame assembled once into one buffer and emitted by a single `write_all()` that retries short writes and `EINTR`; the ~87 KiB frame buffer is `static` so it stays off the stack | `write_frame()`, `write_all()` |
| 5 | `MODE` tracked from record types (`gcov`/`pc`); a mixed harvest is rejected with `EINVAL`; `SEQ` is a real 32-bit record | `apply_record()` |
| 6 | `scripts/build_ifs.sh` creates and exports `TMPDIR="$ROOT/.scratch/tmp"` before qcc/mkifs, and bind-mounts that dir over `/tmp` in a private mount namespace so qcc's glibc `tmpnam()` scratch cannot escape scratch | `scripts/build_ifs.sh` |
| 7 | Integration test: `-nographic -no-reboot`, hard wall-clock deadline, selector reads, QEMU always terminated + reaped; strict envelope (exactly one frame, no duplicate keys, `VERSION=1`, `MODE` in {gcov,pc}, numeric `SEQ`, strict RFC 4648 base64, 8 lowercase hex CRC32 over decoded payload) | `tests/integration/test_ifs_build.py` |
| 8 | TCP exporter kept on the same envelope; `/dev/ser1` still the default; TCP path proven selectable and fail-closed by a second test image | `coverage_resmgr.c`, `cove.build`, `test_ifs_build.py`, ADR 0001 |

## Transport decision (ADR 0001)

- Minimal `cove.build` ships **`/dev/ser1`**, with no `pci-server`, no `io-sock`
  and no `vtnet` in the image. Measured here: `@@COVE_START@@` at 0.35 s, full
  frame at 0.37-0.51 s from QEMU exec; the abandoned pci-server/io-sock/vtnet
  path cost ~1.2 s and still failed to attach the NIC in this IFS.
- The same binary carries the TCP exporter (`-t tcp` / `--transport tcp` /
  `COVE_TRANSPORT=tcp`, `COVE_TCP_HOST`, `COVE_TCP_PORT`) and writes the
  identical `@@COVE_START@@ ... @@COVE_END@@` envelope.
- `libsocket.so.4` is resolved with `dlopen()` + `dlsym()` at run time, not
  linked: the minimal image has no `libsocket` `DT_NEEDED`, so it boots. A real
  TCP link additionally needs a larger image (`io-sock`, `pci-server`, PCI hw
  modules, `slogger2`, `random`/`qcrypto`); that image is not built here and is
  a follow-up ticket, not a rebuild of this binary.
- TCP fails closed: with no io-sock it prints `tcp connect ... failed` and exits
  non-zero, never falling back to `/dev/ser1` (asserted by
  `test_tcp_transport_is_selectable_and_fails_closed`).

## Verification (fresh output)

```
$ rm -rf build && bash scripts/build_ifs.sh
...
qcc ... -o ../build/coverage_resmgr coverage_resmgr.c        # no -lsocket
build_ifs.sh: wrote build/cove-x86_64.ifs                     # rc=0

$ readelf -d build/coverage_resmgr | grep NEEDED
 (NEEDED)  Shared library: [libc.so.6]
 (NEEDED)  Shared library: [libgcc_s.so.1]                    # no libsocket

$ make check-fast
check-fast: no unit tests yet (scaffold only)                 # rc=0

$ python3 -m pytest -q tests/integration/test_ifs_build.py
...                                                           [100%]
3 passed                                                      # exit=0
```

`/tmp` hygiene: `ls /tmp | md5sum` identical before and after a full build, and
zero `*_qcc_*` strays after the TCP test. Probe artifacts from the abandoned
pci-server work (`socklink`, `stackprobe`, `tcp_variant.build` copies, etc.)
were deleted; `.scratch/` now holds only `mkifs/`, `mkifs-tcp/` and `tmp/`, all
gitignored. No Docker, KVM/libvirt or QNX license file is touched.

## Current State & Active Worktrees

Cross-checked with `agent_memory/fleet_status.md`: T-005 is the only
`ready-for-agent` ticket in this worktree; the fleet table update remains LO's.
Note: this worktree had concurrent writers during the session - the test file
was edited by another agent while this worker held it. Final tree was re-read,
re-verified and is stable; treat the committed file as the single source.

## Open Decisions / Blockers / Next Exact Step

- No blockers. Next exact step for LO: run the independent read-only Reviewer
  against `git diff main...wt/t005-qnx-agent-ifs`, then merge.
- Deferred (not a blocker): a real TCP target is a *new, larger* image
  (`io-sock` + `pci-server` + PCI hw modules + `slogger2` + `random`/`qcrypto`).
  The binary needs no change; ADR 0001 records the measured requirements.
- T-006 must keep host-owned lifecycle: the guest keeps serving after FLUSH and
  must not be waited on for poweroff.

## New Pitfalls Logged

Appended to `agent_memory/pitfalls.md`:

1. **Linking `-lsocket` breaks the minimal image** - `libsocket.so.4` becomes a
   `DT_NEEDED` entry and the loader resolves it before `main()`. Use `dlopen()`.
   (Verified: a `-lsocket` probe image dies with `ldd:FATAL: Could not load
   library libsocket.so.4`.)
2. **`qcc` scratch goes to `/tmp` regardless of `TMPDIR`** - driver uses glibc
   `tmpnam()`. Bind `.scratch/tmp` over `/tmp` in a private mount namespace.
3. **`io-sock` will not attach a NIC in a minimal IFS** - it needs `slogger2`,
   a `random`/`qcrypto` service with `/etc/qcrypto.conf`, and a `pci-server`
   with the PCI hw modules loaded. `/dev/socket` appearing does not mean
   `vtnet0` exists; `ifconfig -a` still showed only `lo0`/`enc0`.
