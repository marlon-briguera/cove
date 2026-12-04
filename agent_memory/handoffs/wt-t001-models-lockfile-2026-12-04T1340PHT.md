# Handoff — T-001 Models, Sorted Lockfile I/O & `apply`/`undo`

- **Worktree:** `.worktrees/wt-t001-models-lockfile`
- **Branch:** `wt/t001-models-lockfile`
- **Timestamp:** 2026-12-04T1340 PHT (review rounds 2 and 3 appended)
- **Status:** Complete — Round 3 CHANGES_REQUESTED (3 items) addressed, ready for re-review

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
- `apply_lockfile(harvest, lock_path, qnx_only_map=None) -> Path` — writes the new lock, then saves the prior lock bytes to `coverage.lock.bak` (only when a valid lock existed), returns backup path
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

## Review Round 2 — CHANGES_REQUESTED Fixes (Sol 6.2)

All six findings fixed test-first. New tests were added to `tests/unit/test_models.py` and failed before the implementation changed.

1. **Atomic backup + lockfile write** — `_atomic_write` writes a sibling `.<name>.<rand>.tmp` then `os.replace`. Both `.bak` and `coverage.lock` use it. A corrupt existing lock no longer clobbers a good `.bak` (the lock is parsed before backing it up; parse failure leaves the previous `.bak` untouched). Regression tests: `test_interrupted_write_leaves_lockfile_and_backup_intact` (injects failure into `os.replace` and asserts the lock, backup and no stray temp file), `test_apply_keeps_good_backup_when_existing_lock_is_corrupt`.
2. **Apply signature** — `apply_lockfile(harvest, lock_path, qnx_only_map=None)`; the approved 2-arg call works, `None` preserves the existing lock's `qnx_only_lines`, an explicit map overrides. Tests: `test_apply_without_existing_lock_writes_it_and_skips_backup`, `test_apply_without_qnx_only_map_preserves_existing_lines`.
3. **PlanResult default** — `lock_sha256: str = ""`. Test: `test_plan_result_defaults_lock_sha256`.
4. **Schema validation** — `load_lockfile` requires `schema_version`, `fixture_sha256`, `files`, per-file `qnx_only_lines` and `expected`; rejects `bool` where an int is required (`type(x) is int`), non-string `fixture_sha256`, non-integer line keys, non-integer hit counts, and missing keys with a per-field `ValueError` message. Test: parametrized `test_load_rejects_malformed_lockfiles` (11 cases).
5. **Deterministic round-trip** — `save_lockfile` writes `sorted(set(qnx_only_lines))`; `load_lockfile` also dedupes. Test: `test_save_sorts_and_dedupes_unsorted_qnx_only_lines`.
6. **Scratch-only pytest** — `pyproject.toml` `addopts` gains `--basetemp=.scratch/pytest` (`.scratch/` is gitignored). Test: `test_pytest_temp_files_stay_in_repo_scratch` asserts `tmp_path` lives under the repo's `.scratch/`; a manual `/tmp` listing before/after a run was unchanged (243 entries both times).

**Verification (round 2):** `make check-fast` -> `...........................  [100%]` (27 passed), `compileall` clean.

## Review Round 2 (final 5) — CHANGES_REQUESTED Fixes (Sol 6.2)

All five fixed test-first; the new tests were confirmed failing against the previous `models.py` before implementation.

1. **Recoverable apply** — `apply_lockfile` snapshots the prior `.bak` bytes before writing the new backup and, if the subsequent active-lock write fails, restores that snapshot (or removes a backup it just created). Test: `test_apply_rolls_back_backup_when_second_replace_fails` (fails the 2nd `os.replace`; asserts old `.bak` and old lock survive).
2. **Recoverable undo** — `undo_lockfile` now uses `_atomic_write` instead of `shutil.copyfile`; a failed restore leaves `coverage.lock` intact. Test: `test_undo_failure_does_not_truncate_lockfile`.
3. **Backup before replacement** — `load_lockfile` raises `UnsupportedSchemaVersion` (a `ValueError`) for a non-current `schema_version`; `apply_lockfile` lets it propagate and touches nothing, so a `schema_version=2` lock is never silently overwritten and no backups are written. Test: `test_apply_refuses_unsupported_schema_without_touching_bytes`.
4. **Lockfile schema validation** — `qnx_only_lines` entries and `expected` keys must be `> 0`; hit counts must be `>= 0`. Field-specific `ValueError` messages. Tests: `test_load_rejects_zero_and_negative_qnx_only_lines`, `test_load_rejects_zero_expected_line`, `test_load_rejects_negative_hit_count`.
5. **Scratch staging** — `_staging_dir` finds the repo root (nearest ancestor with `.git`) and stages under `.scratch/` when it is on the same `st_dev`; otherwise falls back to the target's parent. `_atomic_write` also retries beside the target on `EXDEV` (as a safety net for `st_dev` checks that miss bind/overlay mounts). Tests: `test_staging_dir_for_repo_root_lockfile_uses_repo_scratch`, `test_save_in_repo_root_leaves_no_temp_file_in_root`, `test_atomic_write_retries_beside_target_on_exdev`.

**Verification:** `make check-fast` -> `....................................  [100%]` (36 passed), `compileall` clean. `make check-full` also clean (no integration tests yet).

## Review Round 3 — CHANGES_REQUESTED Fixes (Sol 6.2)

1. **Single lock read** — `apply_lockfile` reads `lock_path` bytes once and parses them with the new private `_parse_lockfile_bytes(raw)`; `load_lockfile` delegates to it. `OSError` is no longer swallowed as corrupt JSON — filesystem read errors propagate. Tests: `test_apply_reads_existing_lock_once`, `test_apply_propagates_lock_read_error`.
2. **Backup after lock replacement** — `existing_bytes` is staged in memory; the new `coverage.lock` is atomically replaced first, then `coverage.lock.bak` is written from that snapshot. A failed lock write leaves the prior `.bak` untouched; the old rollback path is gone. Tests: `test_apply_replaces_lock_before_backup`, `test_apply_failed_backup_write_keeps_previous_backup`.
3. **`.scratch/`-only staging** — `_staging_dir` always returns a `.scratch/` directory (repo root when found, else the target's parent), and `_atomic_write` no longer retries beside the target. On `EXDEV` `_write_staged` unlinks the temp and the `OSError` propagates. Test: `test_atomic_write_never_stages_beside_target_on_exdev` (replaces the old retry test).

**Verification (round 3):** `make check-fast` -> 39 passed, `compileall` clean.
