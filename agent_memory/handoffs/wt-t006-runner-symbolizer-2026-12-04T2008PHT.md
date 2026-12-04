# Handoff: T-006 review fixes (Round 2)

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t006-runner-symbolizer`
- **Branch:** `wt/t006-runner-symbolizer`
- **Timestamp:** 2026-12-04T2008PHT
- **Status:** COMPLETE - all 17 CHANGES_REQUESTED findings fixed, green, ready for re-review
- **Base reviewed:** `e3fc7a2` (Round 1)
- **Supersedes:** `wt-t006-runner-symbolizer-2026-12-04T1932PHT.md` for verification numbers

## The 17 Findings and Their Fixes

| # | Finding (Sol 6.2) | Fix |
| :--- | :--- | :--- |
| 1 | Shutdown got its own grace window past the boot deadline | One absolute deadline per harvest shared by boot + shutdown: `_terminate(proc, deadline)` uses `deadline - monotonic()` as the only budget |
| 2 | Partial setup (listener, selector) leaked when spawn/registration failed | `except BaseException: listener.close(); raise` around spawn; selector closed in `finally` before the child is reaped; tests spy on both |
| 3 | Marker matched as a substring of boot noise | `_marker_seen` requires a whole line (start-of-buffer or `\n` before, `\n`/`\r`/EOF after) |
| 4 | TCP consumed serial and socket on separate blocking calls, so a stalled peer could hide a timeout | `_accept_frame` runs one selector over listener + serial fd, returns `(frame, error, partial)` and drains serial concurrently |
| 5 | TCP let a full serial pipe stall the guest before connect | Same selector drain; 200 KB serial test proves the guest still reaches its connect |
| 6 | TCP `--debug-serial` could echo the TCP payload as if it were serial | `_echo` only ever sees `reader.read()` bytes; test asserts `@@COVE_START@@` never hits stderr in TCP mode |
| 7 | TCP failures printed an unbounded tail | `_tail()` = last 15 lines shared by both transports; corrupt-frame test asserts exactly 15 and `serial-line-20` present |
| 8 | NIC was `e1000`, which the QNX `vtnet` driver does not bind | `-device virtio-net-pci,netdev=cove`; test asserts the device and that `e1000` is absent |
| 9 | Staging could write beside an external `--ifs` or into the host temp dir | `models._repo_root` / `_checked_scratch` / `_staging_dir(..., require_repo=True)`; rejects escaping `.scratch` symlinks and a checkout under `gettempdir()`, validates before `mkdir` |
| 10 | Symbolizer accepted a recorded source path outside the repo (basename fallback) | `_repo_relative` resolves against the `.gcno` comp_dir then the repo root, requires `resolve(strict=True)` containment + an existing file, no basename guessing |
| 11 | PC harvest silently dropped unresolved PCs (partial coverage) | Any unresolved PC -> `ERR_ADDR2LINE` naming the first PC; no partial harvest. Also handles addr2line `(discriminator N)` suffixes |
| 12 | A hanging `gcov`/`addr2line` escaped as a raw traceback, not exit 2 | `_run_tool` maps `subprocess.TimeoutExpired` -> `RunnerError("ERR_TOOL_TIMEOUT")` (60s) |
| 13 | `--html` could overwrite `--ifs`, its `.gcno`/`.elf` companions, `--lock` or `--file` | `_companion_artifacts` + `_guard_html_destination`, called by both demo and live plan |
| 14 | Runner/CLI faults lacked a copyable recovery path | `_print_runner_error(error, args)`: timeout -> `--debug-serial` retry + `--demo` disclosure keeping the same `--lock`/`--html`; corrupt/transport -> replay retry. `_retry_command` replays the actual subcommand |
| 15 | `--ifs` + `--demo` silently preferred one | Rejected in both `_plan` and `_apply` before any boot or attachment |
| 16 | Rendered report commands dropped the live options and invented a `--report` default | `render_html(..., live=...)` `plan_fields` carries `--ifs`/`--transport`/`--timeout`/`--debug-serial`; `cmd-apply` and `cmd-file-*` share it; stray `report` default removed; round-trip test re-parses every generated command through `_parser()` |
| 17 | Guest destructor probed `/dev/coverage` before connecting and could double-flush after a PC harvest | `cove_autoflush` connects first, then runs `cove_selftest_pathname()`; `g_collect_done = 1` at the top of both `cove_collect_gcov()` and `cove_collect_pc()`; `tests/unit/test_collector_hooks.py` pins both |

## Also Fixed During Self-Review

Both transports used to decide "expired" *after* shutdown, so a guest that
ignores SIGTERM could turn an early EOF / mid-frame close into a false
`ERR_QEMU_TIMEOUT`. Expiry is now sampled before `_terminate`, and two tests
(`test_eof_before_the_deadline_stays_corrupt_even_if_shutdown_is_slow`,
`test_tcp_mid_frame_close_stays_corrupt_even_if_shutdown_is_slow`) fail if the
sampling moves back after shutdown.

## Verification (fresh, this worktree)

```
$ make check-fast
........................................................................ [ 63%]
........................................................................ [ 95%]
..........                                                               [100%]
226 passed

$ HOME=/home/pancho make check-full
unit: 226 passed   integration: ...  [100%]  (3/3)

$ HOME=/home/pancho PYTHONPATH=src python3 -m cove plan \
    --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock \
    --html .scratch/t006-live.html
[DRIFT]  QNX-only coverage: 66.7% (+33.3 pp vs lock)
[run 1/2] 22 hits
[run 2/2] 22 hits
  - fixtures/hal_qnx.c:39  expected 1, observed 0  return hal_post();
  + fixtures/hal_qnx.c:55  expected 0, observed 1  hal_trace();
  ~ fixtures/hal_qnx.c:999  expected 1, line no longer in source
  ! fixtures/hal_qnx.c:57  expected 0, observed 0; QNX-only, never hit  hal_trace();
4 drift items: 1 newly-uncovered, 1 covered-but-expected-zero, 1 stale, 1 never-hit-qnx-only
HTML report: .scratch/t006-live.html
rc=1

$ ... --transport tcp --timeout 5 ...
cove: error: ERR_TCP_TRANSPORT: tcp harvest on 127.0.0.1:5005 received no frame within 5s
  | ... last 15 serial lines, incl. "pathname selftest rc=0" and the full frame ...
  retry:
    python3 -m cove plan --ifs=build/cove-x86_64.ifs --lock=fixtures/coverage.lock \
      --html=.scratch/t006-tcp.html --transport=tcp --timeout=5
rc=2   (report not written)
```

The live report's generated commands now replay the run that produced them:

```
cove apply --ifs=build/cove-x86_64.ifs --transport=ser1 --timeout=15 --lock=fixtures/coverage.lock
cove plan --ifs=build/cove-x86_64.ifs --transport=ser1 --timeout=15 --lock=fixtures/coverage.lock --file=fixtures/hal_qnx.c
```

## Current State

- Round 1 review: `CHANGES_REQUESTED` at `e3fc7a2`.
- Round 2: all 17 fixed, 226 unit tests (was 188), 3/3 integration, live + TCP runs
  reproduced on this worktree. Guest rebuilt; `pathname selftest rc=0` observed live.
- `agent_memory/pitfalls.md`: TCP note corrected from `e1000` to `virtio-net-pci`.
- T-007 stays blocked until T-006 merges; T-008 still blocked on Gate 3.

Next exact step: independent read-only re-review of
`git diff main...wt/t006-runner-symbolizer`, then merge.

## Known Limits (unchanged, deliberate)

1. **TCP listens on a fixed port 5005.** A second concurrent TCP harvest on the
   same host would collide; the CLI runs harvests sequentially and TCP tests skip
   when 5005 is busy. Minimal serial IFS has no io-sock/pci-server/vtnet, so TCP
   fails closed by design.
2. **`--timeout` is `int` on both subcommands.** Sub-second values remain reachable
   through the Python API.
3. **Fixture object stays `-O0`** (`FIXTURE_OPT ?= -O0`) so the lockfile
   line counts reproduce; agent objects stay `-O2`.
4. **`_TOOL_TIMEOUT_S = 60`** is a single constant for both host tools; not
   configurable, no caller asked for it.
