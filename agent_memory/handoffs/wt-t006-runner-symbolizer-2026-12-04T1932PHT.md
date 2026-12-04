# Handoff: T-006 Host QEMU Runner & Symbolizer

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t006-runner-symbolizer`
- **Branch:** `wt/t006-runner-symbolizer`
- **Timestamp:** 2026-12-04T1932PHT
- **Status:** COMPLETE - ready for independent read-only review
- **Commit:** see `git log -1` on the branch

## Completed Since Last Handoff

| # | Item | Where |
| :--- | :--- | :--- |
| 1 | `runner.py`: `RunnerError` with `code`/`message`/`tail_lines`, `ERR_QEMU_TIMEOUT` / `ERR_FRAME_CORRUPT` / `ERR_TCP_TRANSPORT` | `src/cove/runner.py` |
| 2 | Ephemeral boot: explicit argv list, `shell=False`, `-cpu max -m 256 -nographic -no-reboot -kernel <abs ifs>`; child cwd is `.scratch/`, IFS passed as `resolve()`d abs path | `_argv`, `_spawn`, `run_qemu_harvest` |
| 3 | 15s default timeout, bounded selector loop, `terminate -> wait -> kill -> wait` | `_serial_harvest`, `_terminate` |
| 4 | `transport='ser1'` default; `transport='tcp'` fails closed with `ERR_TCP_TRANSPORT` (no serial, no `--demo` fallback) | `_tcp_harvest` |
| 5 | Serial tail on errors: last 15 lines under `RunnerError.tail_lines`, plus `debug_serial=True` tees raw serial to stderr | `_tail`, `_echo` |
| 6 | `symbolizer.py`: gcov backend stages `.gcno` + decoded `.gcda` + the `.gcno`-recorded source into `.scratch/gcov-*`, runs `ntox86_64-gcov -t`, parses the annotated body, removes the staging dir | `_gcov_harvest`, `_stage_sources`, `_parse_gcov` |
| 7 | Canonical `Harvest`: repo-relative source keys, sorted line numbers, zero-hit executable lines kept (`#####` -> 0) | `_parse_gcov`, `_fixture_digest` |
| 8 | pc backend: `ntox86_64-addr2line -f -C -e <elf>` over 8-byte little-endian PCs, counts call sites per `file:line` | `_pc_harvest` |
| 9 | Tool discovery: `PATH` first, then `/home/pancho/qnx800/host/*/*/usr/bin/<tool>`; both tools injectable | `find_tool`, `_tool` |
| 10 | Clean failures: `ValueError` for bad input (missing IFS/`.gcno`/ELF, mode mismatch, non-8-byte pc payload, path outside the repo), `RunnerError` for tool faults | `symbolize_frame` |
| 11 | CLI live path: `plan --ifs` / `apply --ifs` do a dual harvest (seq 1 and seq 2), symbolize both, reconcile against `--lock`; `RunnerError` -> concise stderr + exit 2; `UNSTABLE` refuses to move the baseline | `_live_harvests`, `_live_plan`, `_live_apply`, `_print_runner_error` |
| 12 | `--transport` / `--timeout` / `--debug-serial` accepted by both `plan` and `apply` and threaded into every boot | `_parser` |
| 13 | Destructor auto-flush for fixtures that never call the collector themselves, guarded by `g_collect_done` so `spike_fixture.c` (explicit flush) cannot emit two frames; `fixtures/hal_qnx.c` untouched | `qnx_agent/collector_hooks.c` |
| 14 | Fixture object built at `-O0` (`FIXTURE_OPT ?= -O0`) while the agent stays `-O2` | `qnx_agent/Makefile` |

## Verification (fresh output)

```
$ make check-fast
........................................................................ [ 38%]
........................................................................ [ 76%]
............................................                             [100%]
rc=0

$ HOME=/home/pancho pytest -q tests/integration/test_ifs_build.py
...                                                                      [100%]
rc=0   (3/3)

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
rc=1   (no crash, no DEMO MODE, no demo repro line)

$ HOME=/home/pancho PYTHONPATH=src python3 -m cove plan --ifs build/cove-x86_64.ifs \
    --lock fixtures/coverage.lock --transport tcp --timeout 4 --html .scratch/t006-tcp.html
cove: error: ERR_TCP_TRANSPORT: tcp harvest on 127.0.0.1:5005 received no frame within 4s
  (no fallback to /dev/ser1)
rc=2   (report not written)
```

The four drift items are exactly the seeded ones in `fixtures/coverage.lock`;
the two live runs agree (22 hits each -> `DRIFT`, not `UNSTABLE`).

## Current State & Active Worktrees

Cross-checked against `agent_memory/fleet_status.md` (updated 2026-12-04 16:15 PHT):

- T-001 .. T-005 are merged on `main`.
- **T-006** — this branch, `ready-for-review`. Suite count on this branch: 188 unit tests
  (was 146 before this ticket: +11 `test_runner.py`, +15 `test_symbolizer.py`,
  +8 live-mode `test_cli.py`, plus the two pre-existing `--ifs` guard tests rewritten).
- T-007 stays blocked until T-006 merges.
- T-008 still blocked on Gate 3.

## Open Decisions / Blockers / Next Exact Step

No blockers. Three decisions the reviewer should look at:

1. **The fixture object is now `-O0` (`qnx_agent/Makefile`).** This is outside the
   literal "modify `__main__.py`" scope, but the lockfile cannot be reproduced
   otherwise. Measured on a real boot with a `-O2` fixture object:
   observed `{..., 24: absent, 32: absent, 39: 0, 44: 0, ..., 49: 1, ...}` vs the
   lock's `{15: 2, 17: 2, 18: 2, 24: 0, 32: 0, 39: 1, 44: 1, ...}` — i.e. the
   inliner folds `hal_post` (counts 2 -> 1) and `hal_trace` (line 44 -> a spurious
   newly-uncovered drift), and lines 24/32 stop being instrumented at all.
   At `-O0` the only mismatches are the four seeded drift items. Overridable with
   `make -C qnx_agent FIXTURE_OPT=-O2 FIXTURE=... all` if a reviewer wants to
   reproduce the comparison. The agent objects stay `-O2`.
2. **TCP harvest listens on a fixed port (5005).** The guest dials
   `10.0.2.2:5005`, which slirp maps to host loopback, so the *host* must be the
   listener and no `hostfwd` rule is involved (`hostfwd` is host->guest and QEMU
   rejected it with "Could not set up host forwarding rule"). Consequence: a second
   concurrent TCP harvest on the same host would collide; the CLI runs the two
   harvests sequentially, and the two TCP unit tests skip when 5005 is busy.
3. **`--timeout` is `int`.** It was already `int` on `plan` before this ticket;
   `apply` mirrors it. Sub-second timeouts are reachable through the Python API
   (`timeout=0.3`) and are what the unit tests use.

Next exact step: independent read-only review of
`git diff main...wt/t006-runner-symbolizer`, then merge, then unblock T-007.

## New Pitfalls Logged

Appended to `agent_memory/pitfalls.md` (all 2026-12-04):

- `[qemu] Guest cwd != repo: relative -kernel vanishes` — the runner's
  `.scratch/` cwd made `-kernel build/cove-x86_64.ifs` unresolvable.
- `[qemu] hostfwd is the wrong direction for the TCP harvest` — and the
  `SO_REUSEADDR` probe detail that made two TCP tests skip.
- `[symbolizer] gcov needs the source text where Source: resolves` — including
  the `.gcno`/`.gcda` stamp-mismatch trap.
- `[qnx] Fixture object must be -O0, agent stays -O2`.
- `[qnx] Fixture destructor needs a forward declaration`.
