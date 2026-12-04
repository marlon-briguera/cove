# Handoff — T-001 Models, Sorted Lockfile I/O & `apply`/`undo`

- **Worktree:** `.worktrees/wt-t001-models-lockfile`
- **Branch:** `wt/t001-models-lockfile`
- **Timestamp:** 2026-12-04T1340 PHT
- **Status:** Complete — ready for independent review

## Skills Loaded
- `test-driven-development` (Red -> Green -> Refactor cycle followed)
- `verification-before-completion` (evidence before claims; `make check-fast` run fresh)
- `robust-python` (frozen dataclasses, boundary parse in `load_lockfile`, explicit errors)
- `pythonic-idioms` (frozen dataclasses, `field(default_factory=...)`, no mutable defaults, `dict`/`tuple` immutability discipline)
- `python-anti-patterns` (no mutable defaults, no bare `except`, stdlib-only, no `assert` for runtime validation)
- `python-best-practices` (annotated public signatures, `pathlib.Path`, stdlib-first, TDD mandatory)

## Files Created
- `src/cove/__init__.py` — package version `0.1.0`, public exports (`Harvest`, `Lockfile`, `FileLock`, `DriftItem`, `DivergenceItem`, `FileSummary`, `PlanResult`, `load_lockfile`, `save_lockfile`, `apply_lockfile`, `undo_lockfile`, `sha256_file`)
- `src/cove/models.py` — frozen dataclasses + deterministic lockfile I/O
- `tests/unit/test_models.py` — 10 behaviour tests, written before production code

## Interfaces Delivered
- Models: `Harvest`, `FileLock`, `Lockfile`, `DriftItem`, `DivergenceItem`, `FileSummary`, `PlanResult` (all `@dataclass(frozen=True)`)
- `save_lockfile(lock, path)` — `json.dumps(..., indent=2, sort_keys=True)` + trailing newline
- `load_lockfile(path)` — parses int line keys, raises `ValueError` on unsupported `schema_version`
- `apply_lockfile(harvest, qnx_only_map, lock_path) -> Path` — copies existing lock to `coverage.lock.bak` (only when a lock exists), writes new baseline, returns backup path
- `undo_lockfile(lock_path)` — restores `.bak` over lock; `FileNotFoundError` when absent
- `sha256_file(path)` — streaming SHA-256 hex digest

## TDD Evidence
1. **RED:** wrote `tests/unit/test_models.py`, ran `make check-fast` -> `ModuleNotFoundError: No module named 'cove.models'` (collection error, feature missing).
2. **RED (second failure, expected reason):** first GREEN left one assertion failing on key ordering assumptions in the test, not the implementation — CPython key_type=0 sorts all-int keys numerically (9, 18, 42), so the test expectation was corrected to the true deterministic output. Added `test_save_is_idempotent_after_load` to pin the real round-trip property.
3. **GREEN:** `make check-fast` -> `.......... [100%]` (10 passed).
4. **REFACTOR:** no duplication; each function one responsibility. No change.

## Verification
`make check-fast` output: `..........  [100%]` — 10 tests passed, `compileall` clean.

## Environment Note
`make check-fast` initially died with `ModuleNotFoundError: No module named 'execnet'` (pytest-xdist autoloads it even with `-p no:xdist`). Resolved by installing `execnet` into the user site-packages (`pip install --user execnet`, v2.1.2). This is an environment-level fix, not a repo change.

## Boundaries Respected
- No `main` edits; no Docker/KVM touches; zero `/tmp` writes (all test I/O under pytest `tmp_path`).
- Python 3.11+ stdlib only; no new runtime dependencies.

## Follow-ups for Consumers
- `apply_lockfile` merges nothing: the written baseline is the observed harvest (that is the apply semantic — promote observed to desired).
- `qnx_only_map` values are `set[int]`; lock stores them as sorted tuples.
- `PlanResult` / `DriftItem` / `DivergenceItem` / `FileSummary` are defined here for T-003/T-004 to consume; not yet exercised beyond construction.
