# Handoff: T-006 review fixes (Round 3)

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t006-runner-symbolizer`
- **Branch:** `wt/t006-runner-symbolizer`
- **Timestamp:** 2026-12-04T2108PHT
- **Status:** COMPLETE - all 12 Round 2 edge cases fixed, green, ready for re-review
- **Base reviewed:** `081c624` (Round 2)
- **Supersedes:** `wt-t006-runner-symbolizer-2026-12-04T2008PHT.md` for verification numbers

## The 12 Findings and Their Fixes

| # | Finding (Sol 6.2) | Fix |
| :--- | :--- | :--- |
| 1 | Shutdown still had a fresh 2s kill wait + 0.2s TCP drain past expiry | `_terminate` reaps with `max(deadline - now, 0.1)`; `_drain` defaults to a zero budget and drains only already-buffered bytes; SIGTERM test tightened to `<= 0.8s` on a 0.3s budget, plus a grandchild-on-the-pipe test (`< 0.75s`) |
| 2 | A serial-reader/selector setup failure could leak listener, pipe, child | Reader construction moved inside `try/finally` that closes the listener, reaps the child and drains/closes the pipe; failure-path test asserts `poll() is not None`, `stdout.closed`, and the port is free again |
| 3 | `@@COVE_END@@` accepted with no trailing newline while the stream was open | `_end_line(seen, eof=False)` requires `\n` / `\r\n`; only `eof=True` accepts a bare final marker (or `\r`). Split-write tests on both transports and both sides of the EOF rule |
| 4 | Listener stayed registered after first accept; serial readiness inferred by identity | Explicit `listen`/`serial`/`client` selector tags, `unregister(listener)` right after `accept()`, `connection.setblocking(False)`; tests for a second concurrent connection and for the accepted socket being nonblocking |
| 5 | TCP teardown injected `"\n"` between acquisition and drained bytes | `reader.text() + _drain(...)`, drained bytes echoed too, so `--debug-serial` and the error tail are faithful; test splits `"split "` / `"line\n"` across acquisition/teardown and asserts one line in both |
| 6 | Scratch validation was spread out, and used `tempfile.gettempdir()` as an external-write probe | One `_scratch_dir()` helper: checkout's `.scratch` must not be a symlink and must resolve to itself; an override must resolve strictly inside it and not be a symlink (`checkout/build` rejected); no `gettempdir()` call. Used for both tools; addr2line gets an absolute ELF |
| 7 | Comp_dir escape was retried against `repo_root`, remapping a same-named file | Comp_dir is authoritative: if `comp_dir / recorded` escapes `source_root`, return `None` instead of falling back. Test has a real external file and a same-named repo file |
| 8 | Only short addr2line output was rejected | `len(output) != 2 * len(pcs)`; excess pairs raise `ERR_ADDR2LINE`, test covers 6 lines for 2 PCs |
| 9 | Corrupt retry dropped the caller's `--debug-serial`; timeout retry did not force it | `_retry_command` appends `--debug-serial` when either requested or forced; tests for both branches |
| 10 | `_repro_command` omitted `--transport`/`--timeout` for `--ifs` at defaults | Live plans append both effective values (as strings); the round-trip test now drives a real CLI invocation with no such flags and re-parses `cmd-repro`/`cmd-apply`/`cmd-file-*`, asserting `ser1`/`15` survive |
| 11 | Collector ordering was checked as source text only | `test_collector_hooks.py` compiles the real `qnx_agent/collector_hooks.c` with gcc against stubbed `<sys/neutrino.h>` and wrapped `open/opendir/readdir/closedir/stat/fopen/unlink`, then asserts an event log: connect before selftest, explicit gcov -> 1 frame, explicit pc -> 1 frame (no destructor gcov flush) |
| 12 | Symbolizer stubs did not prove staged bytes or cwd | gcov stub checks the staged `../fixtures/hal.c` bytes (and the `*/obj` cwd shape); addr2line stub checks the ELF bytes and that its cwd is exactly the validated `.scratch/` |

Each fix was checked against a deliberate mutation of the old behaviour (not just the
new test passing): loose end-marker, fresh SIGTERM grace, 0.2s drain, old partial-setup
ordering, listener kept registered, blocking client, synthetic newline, repo-root
fallback, and `gettempdir()`-based scratch all turn red.

## Verification (fresh, this worktree)

```
$ make check-fast
242 passed

$ HOME=/home/pancho make check-full
unit: 242 passed   integration: 3/3 passed
```

## Known Limits (unchanged, deliberate)

1. **TCP listens on a fixed port 5005.** One TCP harvest at a time; TCP tests skip
   when 5005 is busy. The minimal serial IFS has no io-sock/pci-server/vtnet, so TCP
   fails closed by design.
2. **`--timeout` is `int` on both subcommands.** Sub-second values reachable through
   the Python API only.
3. **Fixture object stays `-O0`** so `fixtures/coverage.lock` reproduces.
4. **`_TOOL_TIMEOUT_S = 60`** is one constant for both host tools.
5. **The C harness stubs `/dev/shmem`** (absent on this host) via linker `--wrap`;
   it proves hook ordering and frame ownership, not the real QNX pathname handler.

Next exact step: independent read-only re-review of
`git diff main...wt/t006-runner-symbolizer`, then merge.
