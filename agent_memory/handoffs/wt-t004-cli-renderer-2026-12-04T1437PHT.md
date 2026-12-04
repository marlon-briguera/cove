# Worker Handoff — T-004 Round 2 (Sol 6.2 CHANGES_REQUESTED fixes)

## 1. Timestamp (PHT) & Branch/Commit

- **Worktree:** `.worktrees/wt-t004-cli-renderer`
- **Branch:** `wt/t004-cli-renderer`
- **Date:** 2026-12-04T1437PHT
- **Base:** `8194532` (T-004 Round 1)
- **Status:** all 8 review findings fixed via TDD; ready for re-review
  (`git diff main...wt/t004-cli-renderer`)

## 2. The 8 Findings -> Change -> Regression Test

| # | Finding | Change | Test |
| :- | :- | :- | :- |
| 1 | `--html` could be the `--lock`/plan input | resolved-path guard before reconciling -> exit 2, lock untouched | `test_plan_rejects_html_that_would_overwrite_the_lockfile`, `..._via_dotdot` |
| 2 | temp staged beside target / not in `.scratch` | `_atomic_write_text` stages in `models._staging_dir(path)` (repo `.scratch/`), `OSError`/`EXDEV` -> exit 2, no temp left | `test_plan_writes_html_atomically_in_repo_scratch`, `..._write_exdev_exits_two...` |
| 3 | repro string was hand-built | `_repro_command()` -> `shlex.join` over the effective argv (incl. `--demo-unstable`, `--file`, backfilled defaults) | `..._replays_the_effective_arguments`, `..._unstable_run_replays_unstable`, `..._fills_in_a_defaulted_lock_and_html` |
| 4 | apply/undo hard-coded `fixtures/coverage.lock`; no per-file buttons | `render_html(result, lock_path=)`; `shlex.join` then `html.escape`; one `cmd-file-<i>` per `result.files` | `..._quote_the_actual_selected_lock_path`, `..._drops_demo_flag_for_a_live_plan`, `..._for_every_file`, `..._defaults_to_coverage_lock...` |
| 5 | plan printed success before writing | write HTML first, print `render_cli` only after `os.replace` succeeds | `..._write_failure_announces_no_success_or_exit_code` |
| 6 | apply UNSTABLE returned 2 | returns `result.exit_code` (1); lock + `.bak` untouched | updated `test_apply_refuses_an_unstable_harvest` |
| 7 | `demo-smoke` matched `0 stale` | requires `"1 <class>"` **and** the exact `-39/+55/~999/!57` diff lines | mutation-checked (below) |
| 8 | banner script never executed | Node subprocess runs the real `<script>` on a minimal DOM stub | `test_html_embedded_script_unhides_the_banner_only_with_demo_flag` |

## 3. TDD Trail (RED first, verified against old source)

New tests were run against a `git archive HEAD src` copy with its own
`fixtures/`; all 10 relevant ones failed RED:

```
FAILED tests/unit/test_cli.py::test_apply_refuses_an_unstable_harvest
FAILED ...::test_plan_rejects_html_that_would_overwrite_the_lockfile
FAILED ...::test_plan_rejects_html_that_resolves_to_the_lockfile_via_dotdot
FAILED ...::test_plan_writes_html_atomically_in_repo_scratch
FAILED ...::test_plan_repro_command_replays_the_effective_arguments
FAILED ...::test_plan_repro_of_an_unstable_run_replays_unstable
FAILED ...::test_plan_write_failure_announces_no_success_or_exit_code
FAILED tests/unit/test_render.py::test_html_apply_and_undo_quote_the_actual_selected_lock_path
FAILED ...::test_html_apply_drops_demo_flag_for_a_live_plan
FAILED ...::test_html_offers_a_copyable_plan_command_for_every_file
```

GREEN after implementation. `make demo-smoke` was also mutation-checked: a
stub that reports `0 stale` now fails with
`demo-smoke: FAIL missing positive count for stale`.

## 4. Verification (fresh, this session)

```
$ make check-fast
python3 -m compileall -q src tests
PYTHONPATH=src pytest -q tests/unit
151 passed in 0.93s
exit 0
```

```
$ make check-full
151 passed + "check-full: no integration tests yet (scaffold only)"
```

```
$ time make demo-smoke
...
  4 drift items: 1 newly-uncovered, 1 covered-but-expected-zero,
                 1 stale, 1 never-hit-qnx-only
...
  [UNSTABLE] 3 divergent lines; drift diff blocked until both harvests agree.
demo-smoke: OK — 4 drift classes + UNSTABLE, exit 1
real 0m0.208s        # < 2s gate
exit 0
```

Seeded-drift direct exit code, and the same-path guard:

```
$ PYTHONPATH=src python3 -m cove plan --demo --lock .scratch/keep.lock \
    --html .scratch/keep.lock
cove: error: --html .scratch/keep.lock would overwrite a plan input; pick another path
exit=2 ; cmp .scratch/keep.lock fixtures/coverage.lock -> lock intact
```

Repro quoting on a spaced path:

```
repro: python3 -m cove plan --demo --lock fixtures/coverage.lock --html '.scratch/a b.html'
```

## 5. Files Changed

| File | Kind | Purpose |
| :--- | :--- | :--- |
| `src/cove/__main__.py` | modify | same-path guard (#1), `.scratch` staging (#2), `shlex` repro (#3), write-before-print (#5), UNSTABLE exit code (#6) |
| `src/cove/render.py` | modify | `lock_path=` param, `shlex.join` copyable commands + per-file `cmd-file-<i>` (#4) |
| `tests/unit/test_cli.py` | modify | +8 tests (#1/#2/#3/#5), #6 updated |
| `tests/unit/test_render.py` | modify | +4 tests (#4), Node execution test (#8) |
| `Makefile` | modify | positive per-class counts + exact diff lines (#7) |
| `agent_memory/pitfalls.md` | append | 4 new `## [scope]` entries |

## 6. Safety / Boundary Checks

- No `/tmp` writes; all staging is `_staging_dir()` -> repo `.scratch/`, with
  an explicit `shortcut:` comment for the EXDEV cross-filesystem case.
- `os.replace`, `shlex.join`, `html.escape` only — no `shell=True`, no new deps.
- Failed writes leave no `.tmp` and print nothing on stdout.
- No Docker/KVM/VM touches; temp/scratch all under `.scratch/`.

## 7. Known Limits / Notes for Reviewer

- #1 guards `--lock` and `--file`; those are the only plan inputs today. When
  T-006 adds live inputs (`--ifs`), add it to the same guard.
- #3's default backfill is textual: if the caller passes `--lock=path` inline,
  it is left as-is (no duplication). `sys.argv` is used when `main(None)` is
  called so a real replay is truthful.
- `render_html` default lock string stays demo-aware for direct library callers;
  the CLI always passes the selected `--lock`.
- HTML can be on a different filesystem from the repo when `--html /elsewhere`:
  the report is staged in `.scratch/` then `os.replace`d, so EXDEV exits 2 with
  a clean message (by design, per #2 — no silent fallback to the target dir).

## 8. Next Exact Step

Reviewer: re-review `git diff main...wt/t004-cli-renderer` read-only, run
`make check-fast` and `make demo-smoke`, confirm each of the 8 findings above,
then LO merges to `main` (T-007 depends on T-004 + T-006).
