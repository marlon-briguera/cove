# Worker Handoff — T-003 Dual-Harvest Reconciler & `?demo=1` Fixture Bundle

## 1. Timestamp (PHT) & Branch/Commit

- **Worktree:** `.worktrees/wt-t003-reconciler-demo`
- **Branch:** `wt/t003-reconciler-demo`
- **Date:** 2026-12-04T1403PHT
- **Ticket:** `docs/tickets/T-003-reconciler-and-demo-fixtures.md`
- **Status:** complete, ready for independent review (`git diff main...wt/t003-reconciler-demo`)

## 2. Completed Since Last Handoff

### Skills loaded

`test-driven-development`, `verification-before-completion`, `robust-python`,
`pythonic-idioms`, `python-anti-patterns`, `python-best-practices`.

Repo docs read: `AGENTS.md`, `CODING_STANDARDS.md`, `GLOSSARY.md`,
`docs/agents/worker-protocol.md`, `agent_memory/pitfalls.md`,
`docs/tickets/T-003-reconciler-and-demo-fixtures.md`, plan Task 3,
`docs/superpowers/specs/2026-12-04-cove-design.md` §3–5, `src/cove/models.py`,
`src/cove/scanner.py`.

### Files created

- `src/cove/planner.py` — `reconcile(...) -> PlanResult`
- `src/cove/demo.py` — `load_demo_harvests(fixtures_dir, unstable=False)`
- `tests/unit/test_planner.py` — 7 tests
- `tests/unit/test_demo.py` — 3 tests
- `fixtures/hal_qnx.c` — seeded deterministic HAL fixture
- `fixtures/coverage.lock` — valid `schema_version: 1`, `fixture_sha256` of
  `hal_qnx.c`, real line numbers, sorted
- `fixtures/harvest_run1.json`, `fixtures/harvest_run2.json` — identical stable pair
- `fixtures/harvest_run2_unstable.json` — run-2-only flaky trace

No existing source file was modified; T-001/T-002 are untouched.

### TDD evidence

- **RED:** `PYTHONPATH=src pytest tests/unit/test_planner.py tests/unit/test_demo.py`
  → `ModuleNotFoundError: No module named 'cove.planner'` / `'cove.demo'` (both
  modules absent; collection error, not an assertion typo).
- **GREEN:** implementations added; 10/10 new tests pass.
- **Corrections made against the tests while red/green** (real findings, not
  test weakening):
  1. Newly-added file: untracked zero-hit non-QNX lines must be
     `newly-uncovered` even with no lock entry (`expected is None`).
  2. `file_filter` must narrow `drifts`/`files` only; run hit totals and the
     QNX-only KPI totals stay harvest-wide, and per-file QNX counts live in
     `FileSummary`.
  3. `qnx_only_lock_hit` counts lock-tracked QNX-only lines whose
     `expected > 0` (not "line present in expected").
- **REFACTOR:** removed a redundant per-file source read introduced during
  green; scanner output is now computed once per file, with a local physical
  line lookup for `source_text`. Behaviour unchanged, suite green.

### Fixture design (drives all 4 classes on the real scanner)

`fixtures/hal_qnx.c` is 63 lines; scanner reports executable lines
`[13,15,17,18,21,23,24,26,29,31,32,34,37,39,42,44,47,49,51,52,55,56,57,61,62]`
and QNX-only lines `[55,56,57]`. Stable dual harvest has 23 hits; the lock
expects:

| Line | State | Lock expects | Observed | Class |
| :--- | :--- | :--- | :--- | :--- |
| 39 | unused `hal_spare` return | 1 | 0 | `newly-uncovered` |
| 55 | debug trace runs on QNX | 0 | 1 | `covered-but-expected-zero` |
| 57 | trace behind `COVE_FLAKY_SEED` | 0 | 0 | `never-hit-qnx-only` |
| 999 | deleted line | 1 | — | `stale` |

Line 56 (`if (getenv(...))`) is QNX-only and hit, so coverage of QNX-only lines
is 2/3 with 1/3 expected-hit in the lock. `harvest_run2_unstable.json` adds one
extra hit on line 57 (`COVE_FLAKY_SEED=1` on run 2), which is exactly the
spec's `--flaky` trigger; `load_demo_harvests(..., unstable=True)` returns
`UNSTABLE`, `exit 1`, one `DivergenceItem(fixtures/hal_qnx.c, 57, 0, 2)`, empty
`drifts` and `files`.

### Verification

```text
$ make check-fast
python3 -m compileall -q src tests            # exit 0
PYTHONPATH=src pytest -q tests/unit
........................................................................ [ 79%]
...................                                                      [100%]
91 passed in 0.14s
```

T-001 + T-002 tests still pass (78 pre-existing + 13 T-003 tests = 91). pytest
basetemp stays in `.scratch/pytest` per `pyproject.toml`.

## 3. Current State & Active Worktrees

Cross-checked `agent_memory/fleet_status.md`: this is Wave 2, T-003 only.
`main` untouched by this worker (nothing merged). T-005 runs in its own
worktree; not touched here.

## 4. Open Decisions / Blockers / Next Exact Step

- **Next exact step (reviewer):** review `git diff main...wt/t003-reconciler-demo`
  in a fresh read-only session; then LO merges before T-004 starts.
- **Decision recorded:** `file_filter` narrows the visible plan, not the run
  KPIs. If T-004's HTML expects filtered KPIs, that is a renderer decision, not
  a planner change.
- **Decision recorded:** a line is `stale` when it is absent from scanner
  output; if its source file is missing entirely, all its lock entries are
  stale.
- `make demo-smoke` is still T-004 scope (`src/cove/__main__.py` does not exist
  yet).

## 5. New Pitfalls Logged

One pitfall appended: `[tests]` pytest basetemp needs `.scratch/` to exist in a
fresh worktree (gitignored, so it is not created by checkout).

## Known limits

- "Executable" means scanner output. Preprocessor directives are not lines
  themselves, so drift is reported on code lines only, per the locked scanner.
- `repro_command` and `lock_sha256` are passthrough/empty here; T-004 wires the
  command text and lock digest.
- The fixture's `hal_spare` is `int hal_spare(void)` (not `static`), so
  `-Werror` does not reject an unused static function when T-005 compiles it.
