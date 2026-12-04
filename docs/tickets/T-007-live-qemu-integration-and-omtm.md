# T-007: Live QNX 8.0 QEMU Integration & OMTM Verification

- **Status:** `review-ready`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-004, T-006
- **Assigned Worker:** DeepSeek V4.1 Flash 1017
- **Worktree / Branch:** `.worktrees/wt-t007-live-qemu-omtm` / `wt/t007-live-qemu-omtm`

## Agent Brief
### Summary
Add end-to-end live QNX 8.0 x86_64 QEMU integration tests proving all hackathon OMTM acceptance criteria under `make check-full`.

### Key Interfaces & Constraints
- **Create:** `tests/integration/test_live_qemu.py`
- **Hard Guardrails:** Ephemeral `qemu-system-x86_64 -nographic -no-reboot` only; zero touches to Docker/KVM; all temp outputs under `.scratch/`.

### Acceptance Criteria
- [x] Live `cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html .scratch/live.html` completes in `<10s` and detects 100% of all 4 seeded drift classes (exit `1`).
- [x] 10 consecutive live QEMU dual-harvest runs produce `0` false `UNSTABLE` verdicts.
- [x] Injected flaky seed triggers `UNSTABLE` with exit `1` (100% catch rate), verified through **unmodified** `python3 -m cove plan` *and* `python3 -m cove apply` subprocesses (PATH shim, no Python seam).
- [x] `make check-full` passes cleanly (277 unit + 8 integration) and fails closed if the QNX SDP or QEMU is missing.
- [x] Live apply -> `[PASS]` -> undo roundtrip: byte-for-byte restore.

### Out of Scope
- Visual HTML mockup polish (T-008), demo video recording.

## Round 2 — Sol 6.2 CHANGES_REQUESTED (de84063), all six fixed

| # | Finding | Fix |
| :-- | :--- | :--- |
| 1 | Live roundtrip asserted fail-closed `[DRIFT]` instead of `[PASS]`; gcov counts main()'s closing brace (45) which the scanner excludes, so an applied lock self-reports stale | `symbolizer._executable_lines` filters every gcov body through `scan_executable_lines` before building the `Harvest`; roundtrip uses a `.scratch/` variant IFS with `COVE_FLAKY_SEED=1` baked in so **both** boots hit 57 (every executable QNX-only line covered) and the real subprocess roundtrip reaches `[PASS]`, 0 drift items. Unit test `test_gcov_harvest_drops_counted_lines_the_scanner_calls_non_executable`. 4-class drift test still on unmodified `build/cove-x86_64.ifs`. |
| 2 | UNSTABLE proved via in-process `main()` monkeypatch, ignoring `--ifs` | Per-run executable `qemu-system-x86_64` shim in `mkdtemp` bin/ prepended to `PATH`; asserts the CLI passed `-kernel <stable>`, counts boots in a state file, and swaps only the kernel on even boots. Two tests: unmodified `plan` and unmodified `apply`, both rc `1`, `[UNSTABLE]`, `! fixtures/hal_qnx.c:57 run1=0, run2=1`, diff blocked, lock + no `.bak` untouched. |
| 3 | Substring asserts (`:570`, `11 stale` could pass) | CLI diffs parsed per line via regex and compared as an exact set; summary counts asserted as one exact sentence. HTML drift rows parsed with `html.parser` (tbody/tr/td), each `(symbol, file:line)` required in its own row; caption/legend cannot satisfy. |
| 4 | `check-full` could silently pass with 0 live tests | `check-full` fails non-zero with a clear diagnostic if the QNX SDP env script or `qemu-system-x86_64` is missing. Negative path verified. |
| 5 | pytest could probe `/tmp` | `ensure-scratch` prerequisite creates `.scratch/tmp` (refusing a symlinked `.scratch` or `.scratch/tmp`); both targets export `TMPDIR`/`TEMP`/`TMP` there. `/tmp` listing unchanged across `check-full`. |
| 6 | Fixed `.scratch/` paths could follow pre-existing symlinks | All generated files (variant IFS, buildfile, gcno copy, reports, lock copies, shim, state) live in `mkdtemp(dir=_scratch_dir(ROOT), prefix="live-qemu-…")`, isolated per test and cleaned up after the module. The criterion path `.scratch/live.html` is validated through `_scratch_dir` and an existing symlink there is unlinked, never followed (verified against a planted symlink). |

### Verification
```
$ make check-fast
277 passed in 15.13s

$ HOME=/home/pancho make check-full
277 passed in 15.18s
8 passed in 31.04s
```

`/tmp` byte-identical before/after; no `.scratch/live-qemu-*` dirs left behind.
