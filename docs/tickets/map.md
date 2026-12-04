# Cove MVP Ticket Map

Plan: [2026-12-04-cove-mvp.md](../superpowers/plans/2026-12-04-cove-mvp.md) | Spec: [2026-12-04-cove-design.md](../superpowers/specs/2026-12-04-cove-design.md)

| ID | Ticket | Blocked By | Worktree / Branch | Status |
| :--- | :--- | :--- | :--- | :--- |
| **T-001** | [Models, Sorted Lockfile I/O & apply/undo](T-001-models-and-lockfile.md) | — | `.worktrees/wt-t001-models-lockfile` (`wt/t001-models-lockfile`) | `ready-for-agent` |
| **T-002** | [C Preprocessor Scanner & Framed Transport Parser](T-002-preprocessor-and-frame-parser.md) | — | `.worktrees/wt-t002-scanner-framing` (`wt/t002-scanner-framing`) | `ready-for-agent` |
| **T-003** | [Dual-Harvest Reconciler, Seeded Fixture & ?demo=1 Bundle](T-003-reconciler-and-demo-fixtures.md) | T-001, T-002 | `.worktrees/wt-t003-reconciler-demo` (`wt/t003-reconciler-demo`) | `blocked` |
| **T-004** | [CLI Entrypoint, Terraform Diff & Escaped HTML Skeleton](T-004-cli-and-renderer-skeleton.md) | T-003 | `.worktrees/wt-t004-cli-renderer` (`wt/t004-cli-renderer`) | `blocked` |
| **T-005** | [QNX 8.0 /dev/coverage Resmgr, 90-Min gcov Spike & mkifs](T-005-qnx-gcov-spike-and-resmgr.md) | — | `.worktrees/wt-t005-qnx-agent-ifs` (`wt/t005-qnx-agent-ifs`) | `ready-for-agent` |
| **T-006** | [Host QEMU Runner & Symbolizer](T-006-qemu-runner-and-symbolizer.md) | T-002, T-005 | `.worktrees/wt-t006-runner-symbolizer` (`wt/t006-runner-symbolizer`) | `blocked` |
| **T-007** | [Live QNX 8.0 QEMU Integration & OMTM Verification](T-007-live-qemu-integration-and-omtm.md) | T-004, T-006 | `.worktrees/wt-t007-live-qemu-omtm` (`wt/t007-live-qemu-omtm`) | `blocked` |
| **T-008** | [Final Gate 3 HTML Report Polish](T-008-final-html-report-polish.md) | T-004, Gate 3 final `mockup.html` | `.worktrees/wt-t008-final-html-polish` (`wt/t008-final-html-polish`) | `blocked-on-gate3` |
