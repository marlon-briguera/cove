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
- [ ] `render_html(result)` matches the approved `docs/design/mockup.html` across `DRIFT`, `PASS`, `UNSTABLE`, Light/Dark modes, and `?demo=1`.
- [ ] `make check-fast` and `make demo-smoke` pass cleanly.

### Out of Scope
- Any changes to `planner.py`, `runner.py`, or `qnx_agent/`.
