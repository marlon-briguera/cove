# T-008 Final HTML Report Polish

- **Status:** `in-progress`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-004, Final user-approved `docs/design/mockup.html`
- **Assigned Worker:** Sol 6.2 (`bili codex --profile sol`); Independent Reviewer: Astra 6.2 (`bili codex --profile astra --sandbox read-only`)
- **Worktree / Branch:** `.worktrees/wt-t008-final-html-polish` / `wt/t008-final-html-polish`

## Agent Brief
### Summary
Integrate the approved HTML mockup, including the Light/Dark toggle and Cove SVG logo and favicon. Preserve HTML escaping and standalone offline rendering. [Approved mockup](../design/mockup.html)

### Key Interfaces & Constraints
- **Modify:** `src/cove/render.py`, `tests/unit/test_render.py`, and affected CLI report assertions in `tests/unit/test_cli.py`.
- **Exclusivity:** Must be executed and visually reviewed exclusively by the user-approved UX/UI panel (**Claude Opus 5.5, Astra 6.2, Sol 6.2, or Gemini 4 Neon (High)**).
- **Security & Accessibility:** Preserve `html.escape(..., quote=True)` on all dynamic values, WCAG 2.2 AA contrast in Light & Dark modes, zero external assets/CDNs, permanent `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner on `demo_mode=True` or `?demo=1`.

### Acceptance Criteria
- [x] Render `DRIFT`, `PASS`, `UNSTABLE`, Light/Dark modes, and the `?demo=1` banner.
- [x] Address all 12 findings from the independent review of `a34fc38`.
- [x] Address all seven findings from the independent review of `cfb769e`.
- [x] Address all four findings from the independent review of `9c794c4`.
- [x] Pass `make demo-smoke` and the renderer suite, including Playwright.
- [x] Pass `make check-fast` with loopback available (`HOME=/home/pancho make check-fast`: `345 passed, 1 skipped in 23.06s`; `HOME=/home/pancho make check-full`: `345 passed, 1 skipped` + `9 passed in 31.99s`).
- [ ] Obtain independent Astra 6.2 approval of the updated branch.

### Review fixes

- The chart and PASS file details use covered-line counts recorded in the selected lockfile. The chart omits unavailable markers. The lockfile card computes the SHA-256 when the result lacks it.
- PASS states zero drift in the selected scope when the plan is scoped or aggregate QNX-only counts differ. The report shows the measured coverage percentage and signed line delta separately. The unchanged-files disclosure shows each file's coverage, QNX-only count, PASS badge, baseline comparison, and plan command.
- The four KPI cards show status badges and the drift breakdown names each class. The chips and row symbols use the approved severity colors. Clicking a row or pressing Enter or Space updates the adjacent Source Drift Inspector and its copyable command.
- UNSTABLE dims the coverage and drift panels and explains why Cove withholds their results. Its three-column divergence table remains available.
- The theme toggle clears its override when the selection matches the OS. The controls, favicon, and theme color then follow OS changes. The header lists effective live inputs or cached harvest paths, and the demo banner offers the matching cached replay.

### Round 2 verification

- The regression tests failed before the renderer changes. The final renderer suite passed all 47 tests, including four Playwright cases.
- `make demo-smoke` passed with the four seeded drift classes and the divergent cached harvest. Headless Firefox under `HOME=/home/pancho` exercised the CLI-generated reports and recorded zero console errors, page errors, and external requests.
- The sandbox denied the TCP socket opened by the auto-loaded pytest plugin. With autoload disabled and the CLI loopback test deselected, `make check-fast` reported 304 passed, 24 skipped, and 1 deselected. The runner tests skipped when their port probe could not open a loopback socket.
- Git metadata is read-only. The reviewed base stays at `a34fc38` and the round 2 commit is in `.scratch/t008-r2.bundle`. [Round 2 handoff](../../agent_memory/handoffs/wt-t008-final-html-polish-2026-12-09T1527PHT.md)

### Round 3 fixes and verification

- The renderer computes the digest and baseline from one read of the selected lockfile. If the bytes differ from the recorded digest, the report retains that digest and omits the baseline marker.
- PASS describes the selected scope for abbreviated `--file` flags. Cached metadata names `fixtures/harvest_run2_unstable.json` when an accepted form of `--demo-unstable` selected it, even if both harvests agreed.
- The selected drift row keeps a 4 px accent bar while another row is hovered. The dimmed UNSTABLE drift panel keeps the Source Drift Inspector heading and blocked explanation without a drift table or caption.
- The four KPI badges and the per-file PASS badge show their icons alongside their labels. The CLI regression passes a temporary `--lock` and checks its distinct SHA-256, 20 covered lines, and marker at 80%.
- All 58 renderer tests and 47 socket-free CLI tests passed. `make demo-smoke` passed. Headless Firefox under `HOME=/home/pancho` verified the CLI reports with minimum selected-row contrast of 6.13:1 in Light mode and 5.75:1 in Dark mode and zero console errors, page errors, or external requests.
- With pytest plugin autoload disabled and the CLI loopback test deselected, `make check-fast` reported 315 passed, 24 runner skips, and 1 deselection. Read-only Git metadata required packaging the commit as `.scratch/t008-r3.bundle`. [Round 3 handoff](../../agent_memory/handoffs/wt-t008-final-html-polish-2026-12-09T1703PHT.md)

### Round 4 fixes and verification

- The demo replay, inspector, and per-file plan commands retain the unstable harvest selection. Apply still parses with its supported options.
- Only the pressed filter chip shows a checkmark and inset outline. Each drift location is an Inspect button that opens the inspector with Enter or Space. The live suite's HTML parser accepted the six-cell rows with their original location text.
- The unscoped PASS headline uses the escaped basename of the selected lockfile.
- The new assertions failed before the renderer changes. All 64 renderer tests and 47 socket-free CLI tests passed after refactoring. `make demo-smoke` reported 4 drift items (1 newly-uncovered, 1 covered-but-expected-zero, 1 stale, 1 never-hit-qnx-only) and 3 divergent lines for UNSTABLE. Both plans exited 1. Playwright Firefox under `HOME=/home/pancho` covered all four fixes in Light and Dark mode with zero console errors, page errors, or external requests.
- With pytest plugin autoload disabled and the CLI loopback test deselected, `make check-fast` reported 321 passed, 24 runner skips, and 1 deselection. The commit is packaged in `.scratch/t008-r4.bundle`. [Round 4 handoff](../../agent_memory/handoffs/wt-t008-final-html-polish-2026-12-09T1758PHT.md)

### Round 5 fixes and verification

- The PASS headline and empty drift message wrap a 64-character lockfile stem plus `.lock` at 320 CSS pixels. Static HTML shows the exact drift locations with disabled Inspect buttons and hidden selection help. JavaScript enables inspection and reveals the help after binding the row handlers.
- Both new regressions failed before the renderer changes. After refactoring, all 66 renderer tests and 47 socket-free CLI tests passed. Firefox under `HOME=/home/pancho` verified 320-pixel reflow and Click, Enter, and Space activation. A separate Firefox run with JavaScript disabled verified the static display.
- `make demo-smoke` passed with the exact counts above. With pytest plugin autoload disabled and the CLI loopback test deselected, `make check-fast` reported 323 passed, 24 runner skips, and 1 deselection. [Round 5 handoff](../../agent_memory/handoffs/wt-t008-final-html-polish-2026-12-09T1837PHT.md)

### Out of Scope
- Changes to `planner.py`, `runner.py`, `__main__.py`, `symbolizer.py`, `qnx_agent/`, or `fixtures/`.
