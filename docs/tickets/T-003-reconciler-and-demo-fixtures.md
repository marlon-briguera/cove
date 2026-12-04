# T-003: Dual-Harvest Reconciler, Seeded C Fixture & `?demo=1` Bundle

- **Status:** `blocked`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-001, T-002
- **Assigned Worker:** TBD
- **Worktree / Branch:** `.worktrees/wt-t003-reconciler-demo` / `wt/t003-reconciler-demo`

## Agent Brief
### Summary
Implement the dual-harvest determinism gate (`UNSTABLE`), four-class drift reconciler, seeded deterministic C fixture (`fixtures/hal_qnx.c`), and disclosed `?demo=1` cached harvest fixtures.

### Key Interfaces & Constraints
- **Create:** `src/cove/planner.py`, `src/cove/demo.py`, `fixtures/hal_qnx.c`, `fixtures/coverage.lock`, `fixtures/harvest_run1.json`, `fixtures/harvest_run2.json`, `fixtures/harvest_run2_unstable.json`, `tests/unit/test_planner.py`, `tests/unit/test_demo.py`
- **Exports:** `reconcile(...) -> PlanResult`, `load_demo_harvests(fixtures_dir: Path, unstable: bool = False) -> tuple[Harvest, Harvest]`.
- **Rules:** Strictly 4 drift classes (`newly-uncovered`, `covered-but-expected-zero`, `stale`, `never-hit-qnx-only`); zero-hit QNX-only line takes precedence as `never-hit-qnx-only`; newly added untracked files classify zero-hit QNX-only as `never-hit-qnx-only` and other zero-hit lines as `newly-uncovered`.

### Acceptance Criteria
- [ ] Failing unit tests written first covering `PASS`, `UNSTABLE` (blocking drift diff), all 4 drift classes, precedence, newly-added files, and demo bundle loading.
- [ ] `make check-fast` passes cleanly.

### Out of Scope
- CLI argument parsing & HTML rendering (T-004), QNX compilation (T-005).
