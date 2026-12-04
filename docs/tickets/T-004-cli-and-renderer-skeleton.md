# T-004: CLI Entrypoint, Terraform Diff & Escaped HTML Skeleton

- **Status:** `blocked`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-003
- **Assigned Worker:** TBD
- **Worktree / Branch:** `.worktrees/wt-t004-cli-renderer` / `wt/t004-cli-renderer`

## Agent Brief
### Summary
Implement `cove` CLI (`plan`, `apply`, `undo`, `serve`), Terraform-style terminal diff output, and a zero-dependency HTML-escaped report renderer so `make demo-smoke` runs end-to-end in under 2 seconds.

### Key Interfaces & Constraints
- **Create:** `src/cove/render.py`, `src/cove/__main__.py`, `tests/unit/test_render.py`, `tests/unit/test_cli.py`
- **Exports:** `render_cli(result: PlanResult) -> str`, `render_html(result: PlanResult) -> str`, `main(argv: list[str] | None = None) -> int`.
- **Security:** Escape every file path, source line, and command via `html.escape(..., quote=True)`. Zero external assets. Always display `DEMO MODE: CACHED QNX 8.0 FIXTURE` when `demo_mode=True` or `?demo=1`.

### Acceptance Criteria
- [ ] Failing unit tests written first for CLI exit codes (`0` PASS, `1` DRIFT/UNSTABLE, `2` error), Terraform symbols (`-`, `+`, `~`, `!`), XSS escaping, `?demo=1` banner, and `apply`/`undo`.
- [ ] `make check-fast` and `make demo-smoke` pass (`<2s`).

### Out of Scope
- Final Gate 3 visual mockup styling (T-008, owned by UX/UI panel), live QEMU runner (T-006).
