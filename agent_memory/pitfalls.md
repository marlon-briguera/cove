# Pitfalls & Workarounds

Append-only log of non-obvious failures, environment gotchas, and verified workarounds. Workers scan relevant `[scope]` headings before coding.

<!-- Format:
## [<scope>] <Short title> (<YYYY-MM-DD>)
- **Symptom:** ...
- **Root Cause:** ...
- **Workaround:** ...
-->

## [qnx] ConnectAttach pid 0 targets the caller, not the server (2026-12-04)
- **Symptom:** Client reads a published chid, calls `ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0)`, fails with `ESRCH` ("No such process").
- **Root Cause:** `pid` argument 0 means "the calling process". chid 1 does not exist there.
- **Workaround:** Publish `"<pid> <chid>"` (resmgr writes `getpid()`), parse both, pass the real pid.

## [qnx] A serviced resmgr must be backgrounded in the startup script (2026-12-04)
- **Symptom:** Resmgr prints "listening on chid 1" and then nothing else in the IFS ever runs.
- **Root Cause:** Without `&` the startup script waits for the never-exiting server.
- **Workaround:** `[pri=50] /proc/boot/coverage_resmgr &`.

## [qnx] /dev/shmem is flat: mkdir() returns ENOSYS (2026-12-04)
- **Symptom:** `profiling:/home: Cannot create directory` then `.gcda` skipped.
- **Root Cause:** libgcov rebuilds the absolute source path under `GCOV_PREFIX`; `/dev/shmem` supports files but not directories.
- **Workaround:** `GCOV_PREFIX=/dev/shmem` with a large `GCOV_PREFIX_STRIP` (e.g. 99) flattens output to `/dev/shmem/<unit>.gcda`.

## [qnx] No len field in a uint16_t-prefixed message struct (2026-12-04)
- **Symptom:** Payloads truncated; `SEQ` came out as a timestamp-like garbage value but the CRC still validated.
- **Root Cause:** `struct { uint16_t type; uint16_t len; uint8_t data[]; }` pads to 4 bytes; `sizeof type + sizeof len + len` under-sends by 2.
- **Workaround:** Drop the length field and use `info.srcmsglen` on the receive side; send `sizeof msg.type + len`.

## [qnx] mkifs -l lines are prepended, and mkifs writes .sym into the CWD (2026-12-04)
- **Symptom:** `Bootstrap section isn't first item in buildfile`; also an untracked `procnto-smp-instr.sym` appeared in the repo root.
- **Root Cause:** `-l` input lines precede the build file; mkifs emits `.sym` next to the CWD by default.
- **Workaround:** Use `${COVE_BUILD}` variables inside the build file and pass `-o .scratch/mkifs`.

## [qemu] QNX 8.0 x86_64 IFS boot in QEMU (2026-12-04)
- **Symptom:** `-serial stdio` produced no output; `-D8250..115200 -zz` with a single dot did not bind COM1.
- **Root Cause:** Default `qemu64` CPU lacks features this SFT uses; startup needs the double-dot PCI form.
- **Workaround:** `-cpu max` and `startup-x86 -D8250..115200 -zz`, plus `devc-ser8250 -u1 3f8,4` for `/dev/ser1`.

## [qnx] Do not link -lsocket into the minimal IFS binary (2026-12-04)
- **Symptom:** `coverage_resmgr` links, but the minimal image cannot exec it: `ldd:FATAL: Could not load library libsocket.so.4` before `main()`.
- **Root Cause:** `-lsocket` records `libsocket.so.4` as a `DT_NEEDED` entry; the dynamic loader resolves it at startup even on code paths never taken.
- **Workaround:** Keep `socket`/`connect`/`inet_pton` behind `dlopen("libsocket.so.4", RTLD_NOW)` + `dlsym()` in the `tcp` transport only. The minimal image keeps `/dev/ser1` and no `libsocket` dependency. A real TCP link still needs an image with `io-sock`, PCI and `/dev/random` (see ADR 0001).

## [toolchain] qcc scratch escapes TMPDIR into /tmp (2026-12-04)
- **Symptom:** `export TMPDIR=.scratch/tmp` still left `file*_qcc_*` directories in `/tmp` after every build.
- **Root Cause:** qcc's driver names its scratch dir with glibc `tmpnam()`, which always returns `/tmp` and ignores `TMPDIR`.
- **Workaround:** after exporting `TMPDIR`, re-exec under `unshare --user --map-root-user --mount` with `.scratch/tmp` bind-mounted over `/tmp`. Build then touches no host `/tmp` entry.

