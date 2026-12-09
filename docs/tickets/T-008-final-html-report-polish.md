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
- [x] Pass `make demo-smoke` and the renderer suite, including Playwright.
- [ ] Pass `make check-fast` with loopback available.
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

### Out of Scope
- Changes to `planner.py`, `runner.py`, `__main__.py`, `symbolizer.py`, `qnx_agent/`, or `fixtures/`.
