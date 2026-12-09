# T-008: Final Gate 3 HTML Report Polish

- **Status:** `in-progress`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-004, Final user-approved `docs/design/mockup.html`
- **Assigned Worker:** Sol 6.2 (`bili codex --profile sol`); Independent Reviewer: Astra 6.2 (`bili codex --profile astra --sandbox read-only`)
- **Worktree / Branch:** `.worktrees/wt-t008-final-html-polish` / `wt/t008-final-html-polish`

## Agent Brief
### Summary
Integrate the user's final approved Gate 3 visual design (`docs/design/mockup.html`, including Dark Mode + Light/Dark toggle and Cove SVG logo/favicon) into `src/cove/render.py` without breaking HTML escaping or zero-dependency offline rendering.

### Key Interfaces & Constraints
- **Modify:** `src/cove/render.py`, `tests/unit/test_render.py`
- **Exclusivity:** Must be executed and visually reviewed exclusively by the user-approved UX/UI panel (**Claude Opus 5.5, Astra 6.2, Sol 6.2, or Gemini 4 Neon (High)**).
- **Security & Accessibility:** Preserve `html.escape(..., quote=True)` on all dynamic values, WCAG 2.2 AA contrast in Light & Dark modes, zero external assets/CDNs, permanent `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner on `demo_mode=True` or `?demo=1`.

### Acceptance Criteria
- [x] `render_html(result)` matches the approved `docs/design/mockup.html` across `DRIFT`, `PASS`, `UNSTABLE`, Light/Dark modes, and `?demo=1`.
- [ ] `make check-fast` and `make demo-smoke` pass cleanly.

### Worker Verification

- The offline report renders the actual verdict, four KPIs, the inline Cove logo and theme-aware SVG favicon, a zero-based coverage chart, and named drift filters with counts. PASS discloses per-file commands. UNSTABLE shows the harvest differences and withholds the drift table.
- The chart labels the per-file lock marker as an estimate. `PlanResult` provides current file coverage and recorded drift.
- All 30 renderer tests and `make demo-smoke` passed. Headless Playwright Firefox under `HOME=/home/pancho` verified the theme toggle and persistence, all five filters, clipboard readback, the chart tooltip, PASS and UNSTABLE, and the `?demo=1` banner. It recorded zero console errors, page errors, and external requests.
- The session denied the TCP socket opened by an auto-loaded pytest plugin, so both exact Make checks stopped before collection. With plugin autoload off and the loopback test deselected, the fast suite reported 287 passed, 24 skipped, and 1 deselected. A separate live-suite run stopped during IFS setup when QNX could not acquire its license lock.
- The linked worktree's Git metadata is read-only in this session. The branch commit and independent Astra 6.2 review are pending. [Worker handoff](../../agent_memory/handoffs/wt-t008-final-html-polish-2026-12-09T1403PHT.md)

### Out of Scope
- Any changes to `planner.py`, `runner.py`, or `qnx_agent/`.
