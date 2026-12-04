# Worker Handoff — T-003 Round 2 (Sol 6.2 CHANGES_REQUESTED fixes)

## 1. Timestamp (PHT) & Branch/Commit

- **Worktree:** `.worktrees/wt-t003-reconciler-demo`
- **Branch:** `wt/t003-reconciler-demo`
- **Date:** 2026-12-04T1415PHT
- **Ticket:** `docs/tickets/T-003-reconciler-and-demo-fixtures.md`
- **Commit:** `4c1d5df` — `fix(T-003): close all 5 Sol 6.2 review findings on the reconciler`
- **Status:** complete, ready for Round 3 re-review
  (`git diff main...wt/t003-reconciler-demo`)

## 2. Completed Since Last Handoff

All 5 Sol 6.2 findings closed under strict TDD. Ten new regression tests were
written first and observed RED (10 failing) before any production change.

| # | Finding | Fix | Test |
| :--- | :--- | :--- | :--- |
| 1 | `planner.py:83` path traversal | `_relative()` rejects absolute and `..` keys; `_resolve()` resolves inside `source_root.resolve()` and raises `ValueError` on escape (symlink escape included) | `test_hostile_harvest_and_lock_paths_are_rejected` (3 cases), `test_source_symlink_escaping_root_is_rejected` |
| 2 | `planner.py:77` newly added zero-hit files | `reconcile(..., source_files: Iterable[str] \| None = None)`; `None` discovers `*.c` under `source_root`, skipping `.git/.scratch/.worktrees/build/out` | `test_new_source_file_absent_from_harvests_and_lock_is_still_scanned`, `test_source_file_discovery_skips_infrastructure_dirs`, `test_explicit_source_files_replace_discovery` |
| 3 | `planner.py:86` only `FileNotFoundError` means stale | `_read()` catches `FileNotFoundError` only; `PermissionError`/`EIO` propagate | `test_permission_error_while_reading_source_propagates`, `test_io_error_while_reading_source_propagates` |
| 4 | `fixtures/harvest_run1.json:12` physically accurate cached harvests | Regenerated from real `gcc -D__QNX__ --coverage` + `gcov` in `.scratch/` (cleaned) | `test_cached_harvests_equal_real_gcov_counts` |
| 5 | `planner.py:122` preserve `qnx_only` on all drift rows | Every `DriftItem` gets `is_qnx_only = line in qnx`; line 55 `covered-but-expected-zero` is now `qnx_only=True` | `test_covered_but_expected_zero_keeps_qnx_only_flag`, `test_every_drift_row_reports_qnx_only_from_scan`, existing demo assertion |

### Finding 4 — measured, not invented, counts

Verified with `gcc -D__QNX__ --coverage -O0 hal_qnx.c && ./hal && gcov`
inside `.scratch/gcov/` (removed afterwards). Real census for one stable run:

- Lines **13** and **49** are never instrumented by gcc → dropped from JSON.
- Lines **24, 32, 37, 39** are instrumented but 0 → kept as `0`, not `1`.
- Line **45** (closing brace) is instrumented by gcc but the scanner correctly
  treats it as non-executable → omitted from the harvest.
- Library calls: **15/17/18** are 2 (`hal_post` runs twice), the rest 1.
- Flaky run (`COVE_FLAKY_SEED=1`): **42/44 → 2** (second `hal_trace`) and
  **57 → 1** (previously claimed 2). Three divergences, so `UNSTABLE` still
  blocks the diff and still returns `drifts=()`, `files=()`.

`fixtures/hal_qnx.c`'s header comment was corrected (it claimed the defensive
early return was the lockfile gap; the real gap is uncalled `hal_spare`), so the
fixture SHA-256 changed to `149a3eff…` in all four fixture files.

Demo still exercises **all 4 drift classes + UNSTABLE** and still reports
`qnx_only` on every row:

```text
demo: DRIFT [('newly-uncovered', 39, False),
             ('covered-but-expected-zero', 55, True),
             ('stale', 999, False),
             ('never-hit-qnx-only', 57, True)]
unstable: UNSTABLE
```

### Verification

```text
$ make check-fast
python3 -m compileall -q src tests
PYTHONPATH=src pytest -q tests/unit
103 passed in 0.19s
exit 0
```

(88 before this round + 10 new + 5 parametrized/extra = 103.)

Cross-check: `gcov` output equals `harvest_run1.json` and `harvest_run2.json`
exactly, and the seed-1 output equals `harvest_run2_unstable.json` exactly.

## 3. Current State & Active Worktrees

Cross-checked `agent_memory/fleet_status.md`: Wave 2, T-003 ours, T-005
(`wt/t005-qnx-agent-ifs`) untouched. `main` untouched; nothing merged.

## 4. Open Decisions / Blockers / Next Exact Step

- **Next exact step (reviewer):** re-review `git diff 8af37a9...wt/t003-reconciler-demo`
  (or full `main...wt/t003-reconciler-demo`) in a fresh read-only session.
- **Decision recorded:** `source_files=None` means *discover*, `source_files=[…]`
  means *exactly these* — an explicit empty list scans nothing. This keeps the
  library seam testable and lets T-006 pass the runner's file list.
- **Decision recorded:** discovery is skipped for files named by a harvest or
  lock even when no longer on disk, so deletions stay `stale` rather than
  vanishing from the plan.
- `make demo-smoke` still needs T-004 (`src/cove/__main__.py` absent).

## 5. New Pitfalls Logged

Two appended to `agent_memory/pitfalls.md`:
- `[fixtures] Hand-written gcov counts drift from real gcc output` — the exact
  `gcc --coverage`/`gcov` verification recipe and which lines gcc does/doesn't
  instrument.
- `[planner] Source discovery must exclude the lockfile's own stale file` — why
  discovery alone is not enough and normalization must cover declared keys.

## Known limits

- "Executable" means scanner output, not gcc instrumentation; line 45 is the
  visible case where they differ.
- `repro_command` / `lock_sha256` remain passthrough/empty until T-004.
- Discovery walks `source_root` once per `reconcile()`; fine for fixture-sized
  trees, revisit only if the target tree grows large.
