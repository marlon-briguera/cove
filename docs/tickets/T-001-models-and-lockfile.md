# T-001: Models, Sorted Lockfile I/O & `apply`/`undo`

- **Status:** `ready-for-agent`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** None
- **Assigned Worker:** TBD
- **Worktree / Branch:** `.worktrees/wt-t001-models-lockfile` / `wt/t001-models-lockfile`

## Agent Brief
### Summary
Implement Cove's canonical Python 3.11+ stdlib data models, deterministic sorted JSON `coverage.lock` loader/writer, and `apply`/`undo` backup semantics with strict TDD.

### Key Interfaces & Constraints
- **Create:** `src/cove/__init__.py`, `src/cove/models.py`, `tests/unit/test_models.py`
- **Exports:** `Harvest`, `FileLock`, `Lockfile`, `DriftItem`, `DivergenceItem`, `FileSummary`, `PlanResult`, `load_lockfile`, `save_lockfile`, `apply_lockfile`, `undo_lockfile`, `sha256_file`.
- **Standards:** Python 3.11+ stdlib only, frozen dataclasses where appropriate, `sort_keys=True` JSON output, zero `/tmp` writes.

### Acceptance Criteria
- [ ] Failing unit tests written first in `tests/unit/test_models.py`.
- [ ] `save_lockfile` / `load_lockfile` round-trips deterministically with sorted keys and integer line keys.
- [ ] `apply_lockfile` copies existing `coverage.lock` to `coverage.lock.bak` before writing updated baseline; `undo_lockfile` restores `.bak` and raises `FileNotFoundError` when absent.
- [ ] `make check-fast` passes cleanly.

### Out of Scope
- Reconciliation logic (T-003), CLI parsing (T-004), QEMU execution (T-006).
