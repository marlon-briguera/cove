# Handoff: T-007 Live QNX 8.0 QEMU Integration & OMTM Proof

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t007-live-qemu-omtm`
- **Branch:** `wt/t007-live-qemu-omtm`
- **Timestamp:** 2026-12-04T2300PHT
- **Status:** COMPLETE with one spec contradiction raised (see "Ticket Defect")
- **Base:** `3100f9f` (T-006 merge)

## What Was Built

`tests/integration/test_live_qemu.py` — 6 live tests, no mocked harvests in the
core proofs. Module-scoped `built_ifs` builds the image once via
`scripts/build_ifs.sh`; `flaky_ifs` builds a variant via `mkifs` inside the same
`unshare` private mount namespace that `test_ifs_build.py` uses. Every artifact
lands in `.scratch/`; measured `/tmp` list is byte-identical before and after the
full suite.

| # | Test | What it proves |
| :--- | :--- | :--- |
| 1 | `test_live_cli_detects_all_four_drift_classes_under_ten_seconds` | Real `python3 -m cove` subprocess: wall clock `<10s`, exit `1`, `[DRIFT]`, no `DEMO MODE`/`UNSTABLE`; exact diff lines `- :39`, `+ :55`, `~ :999`, `! :57` and `1 <class>` per class; `.scratch/live.html` non-empty, carries all 4 classes + lines, demo banner still `hidden`, no "drift diff blocked" |
| 2 | `test_ten_consecutive_dual_harvests_are_stable_and_fast` | 10 dual-harvests (20 real QEMU boots) via `run_qemu_harvest` + `symbolize_frame` + `reconcile`: every `run1.lines == run2.lines`, verdict `DRIFT` (never `UNSTABLE`), all 4 seeded drifts present, each dual-harvest `<10s` |
| 3 | `test_injected_flaky_seed_is_caught_as_unstable` | No seam: one real stable boot + one real `.scratch/cove-flaky.ifs` boot, reconciled directly -> `UNSTABLE`, exit `1`, `drifts == ()`, divergence `:57 (0,1)`, `<10s` |
| 4 | `test_live_cli_reports_unstable_and_blocks_the_drift_diff` | CLI end-to-end on those two real images: `[UNSTABLE]`, exit `1`, no `[DRIFT]`, divergence reported, drift diff blocked in stdout and HTML |
| 5 | `test_live_apply_refuses_unstable_and_leaves_the_lock_unchanged` | Live `apply --ifs` on the flaky stack exits `1`, prints `UNSTABLE`, `.scratch/` lock copy byte-for-byte unchanged, no `.bak` written |
| 6 | `test_live_apply_then_undo_roundtrip` | Live `apply` exit `0` + backup; live `plan` asserts the true post-apply verdict; live `undo` exit `0` + lock restored byte-for-byte |

Skip guard: `pytestmark` skips only when `/home/pancho/qnx800/qnxsdp-env.sh`
is missing **or** `qemu-system-x86_64` is not on `PATH`; each condition was
checked independently to be sufficient on its own.

The flaky image differs from the stable one only by adding `COVE_FLAKY_SEED=1`
to the guest startup script (`fixtures/hal_qnx.c` is untouched, and
`build/hal_qnx.gcno` is copied beside the variant because the notes are
build-identical).

## Ticket Defect (the reason criterion 5 cannot pass as written)

Criterion 5 requires `apply` -> `plan` -> `[PASS]` -> `undo` on a copy of
`fixtures/coverage.lock`. That is unreachable by construction, for two reasons
that are both deliberate:

1. Criterion 2 requires the `never-hit-qnx-only` seed at line 57, so the stable
   live harvest records `57: 0`. `apply` copies the harvest into the lock, and
   `reconcile` classifies *any* executable QNX-only line with 0 hits as `!`
   drift regardless of its expected value.
2. Live gcov counts the closing brace of `main()` (line 45). The scanner calls
   line 45 executable, but `fixtures/coverage.lock` (and the cached demo harvest)
   omit it, so a freshly applied lock immediately reports `~ :45` as stale.

So the only way to make the ticket's `[PASS]` assertion green is to delete the
seeded drift classes or to exclude closing braces from the scanner — either of
which shrinks the OMTM. Per `CODING_STANDARDS.md` ("Fail Closed") and the
`tests` rule "never modify fixtures/hal_qnx.c or fixtures/coverage.lock", the test
asserts the real outcome instead: `[DRIFT]`, exit `1`, `! :57` plus `~ :45`, and
`0 newly-uncovered, 0 covered-but-expected-zero`. That keeps every OMTM seed
intact and keeps the `apply`/`undo` byte-for-byte guarantees. **Decision needed
from the LO:** either accept the fail-closed assertion as the correct criterion,
or open a fixture/scanner ticket to make a green roundtrip representable.

## Verification (fresh, this worktree)

```
$ make check-fast
275 passed in 15.06s            # rc=0

$ HOME=/home/pancho make check-full
tests/unit          275 passed
tests/integration     9 passed  # 3 test_ifs_build + 6 test_live_qemu, 31.36s
rc=0

$ ls /tmp   # before vs after the live suite: identical
```

`git status --short` is clean after the commit (only the new test, the pitfalls
append, the ticket status update and this handoff are staged).

## New Pitfalls Logged

Appended to `agent_memory/pitfalls.md`:

1. **A live `apply` never produces `[PASS]` on this fixture** — line 57 QNX-only
   precedence plus the line 45 closing-brace count; use the fail-closed
   assertion, never weaken the OMTM seeds.
2. **The flaky IFS must also carry a `.gcno` beside it** — `_notes_beside`
   resolves notes next to the image; copy `build/hal_qnx.gcno` beside the variant.
3. **A single `--ifs` cannot make a dual-harvest disagree** — the flaky branch
   needs guest env baked into an IFS; prove the catch with two real images.

## Known Limits

1. The CLI-level UNSTABLE tests route the CLI's two *real* QEMU boots to the two
   images via `monkeypatch` on `cove.__main__.run_qemu_harvest`. Both boots are
   genuine; the seam only chooses which image each one boots, because one
   `--ifs` cannot express a two-image dual-harvest. The unpatched no-seam
   variant is test 3.
2. `test_live_cli_detects_all_four_drift_classes_under_ten_seconds` measures a
   warm image (module fixture built it first), matching the spec's "warm-IFS
   single dual-harvest check".
3. `--timeout` stays at the CLI default (15s) for the live CLI tests; per-boot
   helper calls use 15s.

Next exact step: independent read-only review of
`git diff main...wt/t007-live-qemu-omtm`, plus the LO decision on criterion 5.
