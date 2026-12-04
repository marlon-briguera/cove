# Handoff: T-006 review fixes (Round 3)

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t006-runner-symbolizer`
- **Branch:** `wt/t006-runner-symbolizer`
- **Timestamp:** 2026-12-04T2230PHT
- **Status:** COMPLETE — all 8 Round 3 edge cases fixed, green, ready for re-review
- **Base reviewed:** `c17af73` (Round 3)
- **Supersedes:** `wt-t006-runner-symbolizer-2026-12-04T2108PHT.md` for verification numbers

## The 8 Findings and Their Fixes

| # | Finding (Sol 6.2) | Fix |
| :--- | :--- | :--- |
| 1 | Bare `@@COVE_END@@` with the wire still open was accepted at the deadline | `eof_reached` (actual pipe EOF) is now tracked separately from deadline expiry; only EOF accepts an unterminated final marker. `_end_line` uses exactly `framing.split_lines`' rule: split on `\n`, drop one optional trailing `\r`, never split on a lone `\r`; `_tail` uses the same splitter. TCP bare-marker-while-open is `ERR_TCP_TRANSPORT` with `timed_out=True`. Tests: bare marker held open past the deadline (serial + TCP), a lone `\r` (runner + framing), CRLF accepted |
| 2 | Cleanup did not start at resource acquisition | Listener creation moved into a `_listen()` helper; `_tcp_harvest` is `listener = _listen()` / `try:` and `proc = _spawn(...)` / `try:` with nothing between. `proc.stdout is not None` now sits inside the child `try/finally`, so a missing pipe still reaps and frees the port. Tests: `_NoStdout` fake asserts `poll()`/`wait()` was called and the port is free; the existing reader-setup and spawn-failure tests still pass |
| 3 | Echo and diagnostic tail decoded per chunk / from one transport | One `codecs.getincrementaldecoder('utf-8')('replace')` per harvest, shared by the serial loop, TCP serial drain and teardown drain, flushed with `final=True`. `_drain` now returns raw bytes; the tail is built from `received + drained` (serial and TCP) decoded once. Frame parsing (`extract_frame`) still sees only pre-teardown bytes. Tests: split UTF-8 in the echo, serial teardown line in the tail, TCP `pre \xc3` / `\xa9 post` across acquisition/teardown |
| 4 | Scratch validation duplicated, and probed `tempfile.gettempdir()` | One `models._scratch_dir(checkout, scratch=None)` used by models, runner and symbolizer (symbolizer keeps a thin `_checked_scratch` that only resolves the owning checkout). Rejects a symlinked `.scratch` root, symlinked override, and an override resolving outside `.scratch/`. No `gettempdir()` call anywhere. Tests: identity of the shared helper, nested-symlink escape, and the temp-dir test now asserts the checkout's own `.scratch` is accepted with `gettempdir` booby-trapped |
| 5 | Relative tool paths broke after `cwd=.scratch/` | `_tool` resolves an override containing `os.sep` and not absolute against the caller's cwd; bare names keep PATH lookup. Tests: `bin/fake-addr2line` via `os.path.relpath`, and a bare name found through `PATH` |
| 6 | TCP deadline expiry printed the plain corrupt retry | `RunnerError(timed_out=False)` added; serial and TCP expiry set it. `_print_runner_error` forces `--debug-serial` for `ERR_QEMU_TIMEOUT` **or** `timed_out`, so `ERR_TCP_TRANSPORT` keeps its code and still prints the copyable retry. Tests: both serial and TCP timeout stderr |
| 7 | Explicit PC harness never proved a recorded PC or SEQ | The stubs log `msg:pc=<value>` and `msg:seq=<n>`; the harness calls `__cyg_profile_func_enter()` with 0x400100/0x400200 before `cove_collect_pc(coid, 7)`, and the test asserts the exact event list: both PCs, `seq=7`, exactly one `msg:flush`, no `selftest`/`msg:chunk` |
| 8 | gcc temporaries could escape `.scratch/` | The host `gcc` invocation passes `env={**os.environ, 'TMPDIR': build}`; a spy test asserts `TMPDIR` is the build dir under the test's `.scratch/` |

Each new test was checked against a deliberate mutation of the old behaviour: loose
end-marker acceptance, `splitlines()` framing, per-chunk echo decode, dropped teardown
drain, top-level stdout assert, relative-path pass-through, code-only timeout branch,
and the destructor re-flush all turn red.

## Verification (fresh, this worktree)

```
$ make check-fast
258 passed
$ HOME=/home/pancho make check-full
unit: 258 passed   integration: 3/3 passed
```

## Known Limits (unchanged, deliberate)

1. **TCP listens on a fixed port 5005.** One TCP harvest at a time; TCP tests skip
   when 5005 is busy. The minimal serial IFS has no io-sock/pci-server/vtnet, so TCP
   fails closed by design.
2. **`--timeout` is `int` on both subcommands.** Sub-second values are reachable
   through the Python API only.
3. **Fixture object stays `-O0`** so `fixtures/coverage.lock` reproduces.
4. **`_TOOL_TIMEOUT_S = 60`** is one constant for both host tools.
5. **The C harness stubs `/dev/shmem`** (absent on this host) via linker `--wrap`;
   it proves hook ordering and frame ownership, not the real QNX pathname handler.

Next exact step: independent read-only re-review of
`git diff main...wt/t006-runner-symbolizer`, then merge.
