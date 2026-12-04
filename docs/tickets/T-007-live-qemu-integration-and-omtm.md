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
- [x] `make check-full` passes cleanly (303 unit + 9 integration) and fails closed if the QNX SDP or QEMU is missing.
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

### Verification (at de84063)
```
$ make check-fast
277 passed in 15.13s

$ HOME=/home/pancho make check-full
277 passed in 15.18s
8 passed in 31.04s
```

`/tmp` byte-identical before/after; no `.scratch/live-qemu-*` dirs left behind.

## Round 3 — Sol 6.2 CHANGES_REQUESTED (07ad8ed), all seven fixed

| # | Finding | Fix |
| :-- | :--- | :--- |
| 1 | UNSTABLE CLI check only *selected* well-formed `  ! ` lines, so an extra divergence or a stray drift row was invisible | `_cli_divergence_entries` now collects **every** `  - `/`  + `/`  ~ `/`  ! ` line, asserts each matches the full divergence grammar (no trailing text), and compares the whole list to `EXPECTED_CLI_DIVERGENCES`; a drift row fails the grammar, so zero drift rows is guaranteed. |
| 2 | HTML divergence check only asserted line 57 | `_html_divergence_entries` parses the `Dual-harvest divergence` table (required exactly once) and validates location + both `run N: <n> hits` cells, returning `(file, line, run1, run2)`; compared to all three expected divergences. |
| 3 | Drift-row HTML parser could silently drop empty/unknown/malformed rows | `_TbodyRows` validates every `<tbody>` row: unknown table, nested/empty `<tr>`, stray cell closes, wrong cell count, malformed location and unclosed `<tr>`/`<td>`/`<tbody>` (checked at `</tbody>`, `</table>` and EOF) raise. Full list compared to the 4 expected rows. |
| 4 | `QNX_SDP="${QNX_SDP:-…}"` defaulted on an empty string | `build_ifs.sh` uses `${QNX_SDP-…}` (default only when unset) and rejects empty/whitespace-only or non-regular `qnxsdp-env.sh`. |
| 5 | Python `find_tool` ignored `QNX_SDP` | `symbolizer.find_tool` defaults via `_default_sdp()`, which honours `QNX_SDP` and treats blank as "no SDP" (never `/home/pancho/qnx800`); errors name the blank env. Unit tests cover a non-default fake SDK with tools off `PATH` and the blank case. |
| 6 | Scratch containment only checked the leaf dir | `build_ifs.sh` validates via a short `python3`: `COVE_SCRATCH_DIR` absolute, lexically inside `$ROOT/.scratch`, `.scratch`, every intermediate component, and its `tmp`/`mkifs` children are not symlinks, and the resolved path stays inside `.scratch` — all before `mkdir`/bind-mount/`mkifs`. Unit tests in `tests/unit/test_build_ifs_scratch.py`. |
| 7 | Recorded verification counts were stale | Counts below are from fresh runs of this commit. |

### Verification (Round 3)
```
$ make check-fast
295 passed in 15.20s

$ HOME=/home/pancho make check-full
295 passed in 15.24s
9 passed in 32.84s
```

`/tmp` listing unchanged before/after; no `.scratch/live-qemu-*` dirs left behind.

## Round 4 — Sol 6.2 CHANGES_REQUESTED (581ac87), all four fixed

| # | Finding | Fix |
| :-- | :--- | :--- |
| 1 | `..` was collapsed before the symlink check, so `<symlink>/../guard-probe` escaped | `build_ifs.sh` now rejects any raw `..` segment (`".." in scratch.parts`) before `normpath`/`resolve`, so no resolved form of such a path is trusted. Regression test: symlinked component plus `/../guard-probe`. |
| 2 | HTML cell close tags were not matched to their open tags | `_TbodyRows` records each cell's opening tag and raises `ValueError` when `</td>`/`</th>` does not match. Regression tests cover bad closes in both the DRIFT and UNSTABLE tables. |
| 3 | `_default_sdp()` stripped `QNX_SDP`, silently mapping `'/sdk '` onto `'/sdk'` | `strip()` now only detects empty/whitespace-only values (`None`); the path is built from the raw value. Unit test for a trailing-space `QNX_SDP`. |
| 4 | Installed-SDK smoke test passed no `sdp`, so it skipped the `QNX_SDP` skip condition | `test_real_ntox86_64_gcov_is_discoverable` passes `sdp=symbolizer.QNX_SDP`. |

### Verification (Round 4)
```
$ make check-fast
301 passed in 15.24s

$ HOME=/home/pancho make check-full
301 passed in 15.33s
9 passed in 32.98s
```

`/tmp` listing unchanged before/after; no `.scratch/live-qemu-*` dirs left behind.

## Round 5 — Sol 6.2 CHANGES_REQUESTED (9d66f53), both fixed

| # | Finding | Fix |
| :-- | :--- | :--- |
| 1 | `check-full` validated the SDP through Make's `$(wildcard)`, which drops surrounding spaces: `QNX_SDP=' /home/pancho/qnx800'` was accepted as `/home/pancho/qnx800`, then pytest skipped all 9 live tests and the gate passed | The Makefile no longer pre-expands `QNX_SDP`; `export QNX_SDP` plus a shell-side `[ ! -f "$$QNX_SDP/qnxsdp-env.sh" ]` test the raw, quoted value, so padded and empty values fail closed. `QNX_ENV` is gone. Regression test `test_make_check_full_refuses_a_space_padded_qnx_sdp` runs `make -o check-fast check-full` with `QNX_SDP=' /home/pancho/qnx800'` and asserts non-zero exit plus the diagnostic. |
| 2 | Recorded pytest counts were stale | Counts below are from fresh runs of this commit. |

### Verification (Round 5)
```
$ make check-fast
302 passed in 15.37s

$ HOME=/home/pancho make check-full
302 passed in 15.34s
9 passed in 32.71s
```

Negative paths all exit non-zero with the diagnostic, verified at this commit:
`QNX_SDP=' /home/pancho/qnx800'`, `QNX_SDP='/home/pancho/qnx800 '`, `QNX_SDP=''`.

## Round 6 — Sol 6.2 CHANGES_REQUESTED (014e1dd), all three fixed

| # | Finding | Fix |
| :-- | :--- | :--- |
| 1 | A command-line `QNX_SDP=' /sdk'` override had its leading whitespace stripped by GNU Make 4.4.1 before `export`, so the shell-side check never saw the padding | `Makefile` errors out on `ifeq ($(origin QNX_SDP), command line)` with a message telling callers to pass it via the environment (`QNX_SDP=/path make check-full`). Regression test `test_make_refuses_a_command_line_qnx_sdp`. |
| 2 | The shell test `[ ! -f "$$QNX_SDP/qnxsdp-env.sh" ]` read an empty `QNX_SDP` as `/qnxsdp-env.sh` | The test is now `[ -z "$$QNX_SDP" ] || [ ! -f "$$QNX_SDP/qnxsdp-env.sh" ]`, so an empty value is refused unconditionally. |
| 3 | `test_make_check_full_refuses_a_space_padded_qnx_sdp` depended on the host `/home/pancho/qnx800`, so it could not fail on a host without the SDK | The test builds a fake SDK under `tmp_path` with a regular `qnxsdp-env.sh` and passes `QNX_SDP=' <fake_sdk>'`. Verified red at `9d66f53` on both new tests. |

### Verification (Round 6)
```
$ make check-fast
303 passed in 15.29s

$ HOME=/home/pancho make check-full
303 passed in 15.26s
9 passed in 32.75s
```

Negative paths all exit non-zero with the diagnostic, verified at this commit:
env `QNX_SDP=' /home/pancho/qnx800'`, `QNX_SDP='/home/pancho/qnx800 '`, `QNX_SDP=''`,
and command-line `make check-full QNX_SDP=/home/pancho/qnx800` (refused by origin).
