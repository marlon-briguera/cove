# Handoff: T-005 QNX 8.0 `/dev/coverage` Resmgr, gcov Spike & `mkifs` Build

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t005-qnx-agent-ifs`
- **Branch:** `wt/t005-qnx-agent-ifs`
- **Timestamp:** 2026-12-04T1408PHT
- **Status:** COMPLETE - ready for independent read-only review

## Skills Loaded

- `test-driven-development`
- `verification-before-completion`
- `systematic-debugging`

## Spike Outcome (90-min `__gcov_dump` experiment)

**PASS, well inside the timebox. Fallback not triggered.**

Measured evidence (all inside `.scratch/`, ephemeral `qemu-system-x86_64
-nographic -no-reboot`, no guest disk writes, no Docker/KVM touched):

1. `qcc -Vgcc_ntox86_64 -ftest-coverage -fprofile-arcs` works and emits `.gcno`.
2. QNX 8.0 ships **no** `<gcov.h>` and **no** `libgcov` under `$QNX_TARGET`.
   `__gcov_dump()` is declared locally and `libgcov.a` is linked explicitly from
   `$QNX_HOST/usr/lib/gcc/x86_64-pc-nto-qnx8.0.0/12.2.0/libgcov.a`.
3. `/dev/shmem` is flat: `mkdir()` returns `ENOSYS`, so default
   `GCOV_PREFIX` tree creation fails (`profiling:/home: Cannot create
   directory`). `GCOV_PREFIX=/dev/shmem` + large `GCOV_PREFIX_STRIP` flattens
   output to `/dev/shmem/<unit>.gcda` and succeeds.
4. Minimal IFS produced a **332-byte** `.gcda` (magic `adcg`).
5. Host `ntox86_64-gcov -b -c` decoded it with exact counts: branch line
   **5 hits**, `branch 0 taken 2`, `branch 1 taken 3`,
   `function branchy called 5 returned 100%`.
6. Counts reproducible across boots under the fixed test sequence.

Decision recorded in `docs/decisions/0001-target-coverage-collector.md`:
**gcov backend wins**; the `-finstrument-functions` backend stays implemented
behind the same frame protocol.

## Delivered

| File | Purpose |
| :--- | :--- |
| `qnx_agent/coverage_proto.h` | shared wire contract + CRC32 (no length field; see pitfall) |
| `qnx_agent/coverage_resmgr.c` | `/dev/coverage` via `ChannelCreate`/`MsgReceive`/`MsgReply`; 64 KiB bounded RAM buffer; frames over `/dev/ser1` |
| `qnx_agent/collector_hooks.c` | gcov backend (default) + `-finstrument-functions` backend |
| `qnx_agent/spike_fixture.c` | T-005 self-test fixture (does **not** touch `fixtures/hal_qnx.c`) |
| `qnx_agent/Makefile` | `qcc` build, C11, `-Wall -Wextra -Werror` |
| `qnx_agent/cove.build` | IFS descriptor; host paths via `${COVE_BUILD}` |
| `scripts/build_ifs.sh` | builds `build/cove-x86_64.ifs`, `.elf`, `.gcno` |
| `docs/decisions/0001-target-coverage-collector.md` | ADR with spike evidence |
| `tests/integration/test_ifs_build.py` | build + one ephemeral QEMU boot + CRC32 verification |

`scripts/build_ifs.sh` compiles `fixtures/hal_qnx.c` when present, else
`qnx_agent/spike_fixture.c`. Both paths were exercised; the T-003 fixture is
installed as `/proc/boot/hal_qnx` either way. `-I.` is set so the T-003 fixture
can `#include "coverage_proto.h"`.

## Verification (fresh output)

```
$ make check-fast
check-fast: no unit tests yet (scaffold only)          # rc=0

$ make check-full
check-fast: no unit tests yet (scaffold only)
..                                                     [100%]

$ python3 -m pytest -q tests/integration/test_ifs_build.py
..                                                     [100%]
2 passed in 1.18s
```

Mutation check (proves the CRC assertion is real, not tautological): flipping
the C `cove_crc32` final XOR produced
`AssertionError: CRC32 mismatch over decoded payload`; restoring it went green
again. The C CRC agrees with Python `zlib.crc32` on the same bytes.

Guardrails: no `/tmp` writes, no `shell=True`, no Docker/KVM references, no QNX
license files staged.

## Non-obvious Pitfalls (also appended to `agent_memory/pitfalls.md`)

1. **`ConnectAttach` pid 0 means "caller"**, not "the server". Publishing only
   a chid gives `ESRCH`. `/dev/shmem/coverage.chid` therefore holds
   `"<pid> <chid>"`.
2. **A serviced resmgr must be backgrounded (`&`) in the startup script**, or the
   script waits forever and the fixture never starts.
3. **`/dev/shmem` cannot `mkdir`** (`ENOSYS`); use `GCOV_PREFIX_STRIP`.
4. **Don't put a `len` field in a `uint16_t`-prefixed message struct**: the
   compiler pads to 4 bytes, so `sizeof type+len+len` truncates payloads and
   silently corrupts `SEQ`/CRC. The final struct has no length field and reads
   `info.srcmsglen` instead.
5. **`mkifs -l` lines are prepended, not appended**; `-l` before the bootstrap
   breaks "Bootstrap section isn't first item". Use `${COVE_BUILD}` variables in
   the build file.
6. **`mkifs` writes `.sym` files into the CWD**; `-o .scratch/mkifs` keeps the
   repo root clean.
7. **`QEMU -serial stdio` needs `-cpu max`** for this SFT; also
   `-D8250..115200` (double dot) to pick up COM1.

## Notes / Limits for Reviewer & T-006

- The guest **keeps serving after FLUSH** (correct for a device server). The
  host owns lifecycle: the integration test terminates QEMU once it has read
  `@@COVE_END@@`. T-006's runner should do the same and must not block on guest
  poweroff.
- One `.gcda` per harvest is guaranteed by building `collector_hooks.c` **without**
  coverage instrumentation, so the only instrumented unit is the fixture.
- `MODE` is currently fixed to `gcov` in the resmgr; the pc backend's
  `cove_collect_pc` is present but the resmgr does not yet switch `MODE=pc`.
  T-003/T-006 may need a `MODE` set selector if the fallback is ever activated.
- The `.gcno` must ship with the host tooling
  (`build/hal_qnx.gcno`); without it `gcov` cannot map counters to lines.
- `make check-fast` currently reports "no unit tests yet" — T-005's tests are
  integration-only by design; no unit test was added for Python code because
  T-005 adds no Python production code.
