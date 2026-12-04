# 0001: Target Coverage Collector

- **Status:** accepted
- **Date:** 2026-12-04
- **Ticket:** T-005
- **Supersedes:** none
- **Superseded by:** none

## Context

Cove must observe which source lines a seeded C fixture actually executes on a
real QNX 8.0 x86_64 target, then ship that observation to a Linux host for
symbolization and drift comparison.

The design spec fixes the wire envelope (`@@COVE_START@@ ... CRC32 ...
@@COVE_END@@`) and fixes `/dev/coverage` as a native user-space resource
manager. It leaves the *inside* of the payload open, with a contract: spend at
most 90 minutes proving out compiler-generated gcov data first, and fall back if
that is blocked.

Two candidate backends:

| Backend | Target cost | Host decode | Determinism |
| :--- | :--- | :--- | :--- |
| `__gcov_dump` (gcov) | `-ftest-coverage -fprofile-arcs`, link `libgcov.a`, emit `.gcda` | `ntox86_64-gcov` against the `.gcno` | Exact line + branch counts |
| `-finstrument-functions` (pc) | Compiler callbacks; append call-site PCs | `ntox86_64-addr2line` against the ELF | Per-invocation PC stream |

## Spike: 90-minute `__gcov_dump` experiment

Run inside `.scratch/` only, entirely on an ephemeral
`qemu-system-x86_64 -nographic -no-reboot`. No Docker or KVM VM was touched, no
guest disk was written, and no QNX license file was copied.

**Result: PASS, in well under the timebox.**

Evidence collected:

1. `qcc -Vgcc_ntox86_64` compiles with `-ftest-coverage -fprofile-arcs` and
   produces a `.gcno` sidecar.
2. There is **no** `libgcov.so`, `libgcov.a` on `$QNX_TARGET`, and **no**
   `<gcov.h>` in the QNX 8.0 headers. `__gcov_dump()` must be declared locally,
   and the archive must be linked explicitly from
   `$QNX_HOST/usr/lib/gcc/x86_64-pc-nto-qnx8.0.0/12.2.0/libgcov.a`. There is no
   `-lgcov` convenience.
3. `/dev/shmem` is a flat RAM filesystem: `mkdir()` there returns `ENOSYS`.
   libgcov builds a prefix directory tree from the absolute compilation path, so
   the default `GCOV_PREFIX` layout fails with
   `profiling:/home: Cannot create directory`. Setting
   `GCOV_PREFIX=/dev/shmem` with a large `GCOV_PREFIX_STRIP` flattens the
   output to `/dev/shmem/<unit>.gcda` and succeeds.
4. A minimal IFS (startup, procnto, libc, `libgcc_s`, `libgcov.a` linked
   statically) emits a **332-byte** `.gcda` blob to `/dev/shmem`. Magic is
   `adcg`.
5. A Linux host runs `ntox86_64-gcov -b -c` over the decoded blob and reports
   exact counts. For the probe's branch line:
   `5: 9:static int branchy(int x){...}` plus `branch 0 taken 2`,
   `branch 1 taken 3`, and `function branchy called 5 returned 100%`.
6. Repeat boots produce the same counts: gcov counters are a pure function of
   the fixed test sequence.

Nothing in the spike was blocked, so the fallback contract was not triggered.

## Decision

**Use the gcov backend (`__gcov_dump`) as Cove's target collector.**

Specifically:

- The fixture is compiled with `-ftest-coverage -fprofile-arcs` and linked
  against `libgcov.a`.
- The transport layer (`collector_hooks.c`, `coverage_resmgr.c`) is deliberately
  **not** instrumented, so each boot yields exactly one `.gcda`: the fixture's.
  This keeps a harvest attributable to one binary and one test sequence.
- Coverage state is written only under `/dev/shmem` with
  `GCOV_PREFIX_STRIP=99`. Guest disk is never written.
- The `.gcda` bytes are streamed in `COVE_REC_CHUNK` messages to `/dev/coverage`,
  which buffers them in a bounded 64 KiB RAM buffer and emits one framed block
  over `/dev/ser1` on `COVE_REC_FLUSH`.

The `-finstrument-functions` path stays implemented in `collector_hooks.c`
(`cove_collect_pc`, `__cyg_profile_func_enter`) but unused by default. It is
retained because it shares the same frame protocol, so switching backends is a
one-line fixture change plus a host symbolizer mode, not a protocol change.

## Transport: `/dev/ser1` ships; TCP is compiled in and opt-in

The minimal `qnx_agent/cove.build` image ships **`/dev/ser1` as the default
transport**. It contains no `pci-server`, no `io-sock` and no `vtnet` driver
(measured on this host: `@@COVE_START@@` at 0.35 s and the complete frame at
0.37-0.51 s wall clock from `qemu-system-x86_64` exec, versus ~1.2 s for the
pci-server/io-sock/vtnet bring-up path this image dropped).

The same `coverage_resmgr` binary also carries a TCP exporter
(`--transport tcp` / `-t tcp` / `COVE_TRANSPORT=tcp`, host and port from
`COVE_TCP_HOST` / `COVE_TCP_PORT`) emitting the identical
`@@COVE_START@@ ... @@COVE_END@@` envelope. It resolves `libsocket.so.4` with
`dlopen()` at run time instead of linking it, so the minimal image boots with
no socket dependency (`ntox86_64-readelf -d build/coverage_resmgr` lists only
`libc.so.6` and `libgcc_s.so.1`). `tests/integration/test_ifs_build.py`
rebuilds one image with `--transport tcp` and asserts the server selects TCP
and fails closed (no frame silently leaks out over `/dev/ser1`) when no stack
is present.

Bringing up a real TCP link is **not** part of this image. Measured under QEMU,
`io-sock` starts and creates `/dev/socket`, but only after `slogger2` and a
`/dev/random` service (`random`, which needs `qcrypto`/`libcrypto` and
`/etc/qcrypto.conf`) are running. Attaching the virtual NIC additionally needs
`pci-server` plus the PCI hardware modules (`pci_hw-Intel_x86.so`,
`pci_server-buscfg-generic.so`, ...), which then failed to load in this minimal
IFS. A usable TCP target is therefore a **separate, larger image** (`io-sock` +
PCI + crypto), not this minimal one. The binary needs no rebuild to use it.

## Consequences

**Good**

- Line and branch hit counts arrive with no host-side heuristics; `gcov` is the
  reference decoder for its own format.
- Determinism holds: identical fixed test sequence gives identical counts, which
  is what the dual-harvest gate needs.
- One `.gcda` per boot gives a clean harvest boundary.

**Costs / constraints**

- The `.gcno` produced at build time must travel with the host tooling;
  `scripts/build_ifs.sh` copies it to `build/hal_qnx.gcno`. Without it, `gcov`
  cannot map counters to lines.
- `libgcov.a` is linked statically into the fixture, so the fixture ELF is
  larger than the pc variant.
- Host must use the matching toolchain's `ntox86_64-gcov`; a mismatched gcov
  version will reject the notes file.
- The fixture must remain a single instrumented translation unit that is dumped
  before exit. Multi-binary targets would need a per-binary selection rule.

## Follow-ups

- T-006 (host runner/symbolizer) consumes the `.gcda` and `.gcno` and must fail
  closed on a missing or mismatched notes file.
- If a later target needs per-invocation call graphs rather than line counts,
  switch the fixture to `cove_collect_pc`; the wire protocol does not change.
