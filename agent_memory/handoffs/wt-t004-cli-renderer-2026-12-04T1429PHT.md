# Worker Handoff — T-004 CLI Entrypoint, Terraform Diff & Escaped HTML Skeleton

## 1. Timestamp (PHT) & Branch/Commit

- **Worktree:** `.worktrees/wt-t004-cli-renderer`
- **Branch:** `wt/t004-cli-renderer`
- **Date:** 2026-12-04T1429PHT
- **Ticket:** `docs/tickets/T-004-cli-and-renderer-skeleton.md`
- **Base:** `abb1d38` (`main` after T-003 merge)
- **Status:** complete, ready for independent read-only review
  (`git diff main...wt/t004-cli-renderer`)

## 2. Files Created / Changed

| File | Kind | Purpose |
| :--- | :--- | :--- |
| `src/cove/render.py` | create | `render_cli(result, report_path=None) -> str`, `render_html(result) -> str` |
| `src/cove/__main__.py` | create | `main(argv=None) -> int` + `plan` / `apply` / `undo` / `serve` |
| `tests/unit/test_render.py` | create | 15 CLI/HTML behaviour tests (symbols, delta, escaping, banner, UNSTABLE) |
| `tests/unit/test_cli.py` | create | 17 CLI tests (exit 0/1/2, apply/undo roundtrip, `--ifs` fail-closed, serve, atomic write) |
| `Makefile` | modify | `demo-smoke` now asserts exit `1` + 4 classes + `UNSTABLE` instead of letting `make` fail on the expected non-zero plan |
| `agent_memory/pitfalls.md` | append | 4 new `## [scope]` entries (see §5) |

Total suite: **139 passed** (was 107 pre-T-004; +32 new).

## 3. TDD Trail (every behaviour watched RED first)

1. `tests/unit/test_render.py` + `tests/unit/test_cli.py` written first.
2. Ran them:
   ```
   tests/unit/test_render.py:14: ModuleNotFoundError: No module named 'cove.render'
   tests/unit/test_cli.py:12:    ModuleNotFoundError: No module named 'cove.__main__'
   ```
   Collection error = feature missing (correct RED).
3. Implemented `src/cove/render.py` then `src/cove/__main__.py`.
4. Mid-run RED findings (each one a real bug the tests caught):
   - `apply` refused DRIFT, but the seeded fixture *is* DRIFT by design ->
     narrowed the guard to `UNSTABLE` only (test:
     `test_apply_refuses_an_unstable_harvest`).
   - `main(["bogus"])` raised `SystemExit`; contract is `-> int` -> private
     `_UsageExit` + `_Parser.exit` override (tests:
     `test_unknown_command_returns_two_instead_of_raising`,
     `test_help_returns_zero`).
   - `mkstemp` -> report was `0600` -> `chmod(0o666 & ~umask)` before replace
     (assert in `test_plan_writes_html_atomically_in_its_own_parent`).
   - `--file` was parsed but ignored -> wired through
     `reconcile(..., file_filter=...)` (`test_plan_file_filter_narrows_the_diff`).
5. Refactor: extracted `_command_block`, `commands`, `summary` in `render.py`
   to get under the 100-col limit; hoisted the divergence table into its own
   `<section id="divergences">` so the `id="drift"` section has no `<table>` on
   UNSTABLE.

## 4. Behaviour Contract Delivered

### CLI (`render_cli`)
- Top banner `[PASS]` / `[DRIFT]` / `[UNSTABLE]` + QNX-only coverage `%` and
  `± pp vs lock` (or `n/a` when there are no QNX-only lines).
- `[run 1/2] N hits` / `[run 2/2] N hits`; `DEMO MODE: CACHED QNX 8.0 FIXTURE`
  + repro command only when `demo_mode=True`.
- One Terraform symbol per drift class: `-` newly-uncovered, `+`
  covered-but-expected-zero, `~` stale, `!` never-hit-qnx-only. Line 57 is `!`
  only (never double-printed as `-`).
- UNSTABLE prints `! file:line  run1=X, run2=Y`, states the diff is blocked, and
  omits every drift line.
- `HTML report: <path>` only when the caller passes `report_path`.
- `Exit N` as the last line.

### HTML (`render_html`)
- `<!DOCTYPE html>`, semantic `header/main/section/footer`, inline `<style>`
  and verysmall vanilla `<script>`. Zero `<link>`, `<script src>`, `@import`,
  `http://`/`https://`, CDN or font reference (asserted).
- Every path, source line and command goes through
  `html.escape(str, quote=True)` (asserted with `<script>alert(...)` payloads,
  including a `</td></tr></table><script>` breakout attempt).
- `#demo-banner` is visible for `demo_mode=True`; `hidden` otherwise and
  revealed by JS on `?demo=1` (`URLSearchParams(...).get('demo')`).
- Copyable `cmd-repro` / `cmd-apply` / `cmd-undo` blocks with `data-copy`
  buttons; UNSTABLE shows a divergence table + explicitly withholds the drift
  table.

### CLI subcommands & exit codes
- `plan [--ifs] [--lock] [--html] [--file] [--transport ser1|tcp] [--timeout]
  [--debug-serial] [--demo] [--demo-unstable]` -> `0` PASS, `1` DRIFT/UNSTABLE,
  `2` usage/env error.
- `apply [--ifs | --demo] [--lock]` -> refuses `--ifs` (exit `2`, no fallback),
  refuses only `UNSTABLE`, otherwise writes lock + `.bak`.
- `undo [--lock]` -> restores `.bak`; missing backup -> exit `2` with the backup
  path in the message.
- `serve [--dir out] [--port 8080]` -> `ThreadingHTTPServer` bound to
  `127.0.0.1` only (tested via a real loopback request).
- `main(["--help"])` -> `0`; unknown verb / bad `--timeout` -> `2` (no
  `SystemExit` leaks).

## 5. Verification (fresh, this session)

```
$ make check-fast
python3 -m compileall -q src tests
PYTHONPATH=src pytest -q tests/unit
139 passed in 0.80s
exit 0
```

```
$ make demo-smoke
[DRIFT]  QNX-only coverage: 66.7% (+33.3 pp vs lock)
...
  - fixtures/hal_qnx.c:39  expected 1, observed 0  return hal_post();
  + fixtures/hal_qnx.c:55  expected 0, observed 1  hal_trace();
  ~ fixtures/hal_qnx.c:999  expected 1, line no longer in source
  ! fixtures/hal_qnx.c:57  expected 0, observed 0; QNX-only, never hit  hal_trace();
4 drift items: 1 newly-uncovered, 1 covered-but-expected-zero, 1 stale, 1 never-hit-qnx-only
...
[UNSTABLE] ... 3 divergent lines; drift diff blocked until both harvests agree.
demo-smoke: OK — 4 drift classes + UNSTABLE, exit 1
make demo-smoke exit=0 elapsed=196ms      # < 2s gate
```

Seeded-drift exit code, direct:
```
$ PYTHONPATH=src python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html
exit=1
```

`apply`/`undo` roundtrip on a scratch copy: `apply` exit 0 + `.bak` written,
`undo` restores byte-for-byte, second `undo` exit 0.

`--ifs` fail-closed even when `--demo` is also passed: exit `2`, no HTML
written, message names T-006. `check-full`: 139 passed + "no integration tests
yet".

## 6. Safety / Boundary Checks

- No `/tmp` writes: HTML stages beside its own parent via `tempfile.mkstemp`;
  pytest `--basetemp` stays in `.scratch/`.
- No `shell=True`, no subprocess, no Docker/KVM/VM touches.
- Report is atomic (`os.replace`) and is cleaned up (`.tmp` removed) if the
  write/replace fails (`test_html_write_failure_leaves_no_partial_report`).
- Demo output is always labelled; live `--ifs` never falls back to demo.
- `.scratch/` used for all scratch artifacts.

## 7. Known Limits / Notes for Reviewer & T-006

- `--ifs` / `--transport` / `--timeout` / `--debug-serial` are parsed but the
  live path is intentionally not wired (T-006). `--ifs` returns `2` and names
  T-006 rather than silently running demo.
- `apply` uses the *stable demo harvest*; it does not persist `lock_sha256`, and
  `render_html` shows `not recorded` until T-006/T-007 populate it.
- `--file` filters the table and per-file summaries (planner behaviour); the
  top-level QNX-only counters stay harvest-wide by design.
- `serve` is `ThreadingHTTPServer` (not the single-threaded
  `SimpleHTTPServer`) because a browser holds a keep-alive slot while loading a
  report's assets; it is still stdlib only and binds loopback.
- HTML visual polish / Gate 3 layout is explicitly out of scope here (T-008);
  this is the zero-dependency, correctly-escaped skeleton.

## 8. Next Exact Step

Reviewer: review `git diff main...wt/t004-cli-renderer` in a fresh read-only
session, exercise `make check-fast` and `make demo-smoke`, then LO merges to
`main` (unblocks T-007 once T-006 lands).
