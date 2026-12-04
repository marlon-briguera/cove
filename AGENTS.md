# Cove — Agent Operating Map

Cove is a QNX 8.0 x86_64 coverage-plan CLI and static HTML drift reporter (QNX Global Hackathon).

## Standing Invariants
- **Roles:** Lead Orchestrator (LO) plans, decomposes tickets, dispatches, and integrates; Coding Workers build one ticket per isolated worktree (`.worktrees/wt-<slug>`); Independent Read-Only Reviewer approves `git diff main...wt/<slug>` before any merge to `main`.
- **TDD & Gates:** Write a failing test before production code (Red -> Green -> Refactor). Run `make check-fast` on every change and `make check-full` before merging.
- **UX/UI Exclusivity:** Visual UI, branding, logos, HTML mockups, and visual reviews are exclusively produced and reviewed by **Claude Opus 5.5, Sol 6.2, and Gemini 4 Neon (High)** (user-approved Gate 3 panel; Sol 6.2 replaces Astra 6.2).
- **Format Rule:** Author tickets, handoffs, pitfalls, specs, plans, and agent docs in Markdown (`.md`). Use JSON only for machine-parsed artifacts (`coverage.lock`, harvest fixtures).
- **Infrastructure Boundary:** Leave all existing Docker containers and KVM/libvirt VMs untouched. Launch only Cove's own ephemeral `qemu-system-x86_64` process (`-nographic -no-reboot`) and write temp files only under `.scratch/` (never `/tmp`).
- **Secrets Hygiene:** Keep `.env` and QNX SDP license files outside Git.

## Context Pointers
- **Coding, TDD, security, and review rules** -> `CODING_STANDARDS.md`
- **Canonical domain terms (drift classes, lockfile, dual-harvest)** -> `GLOSSARY.md`
- **Live fleet state, pitfalls, and PHT handoffs** -> `agent_memory/fleet_status.md`, `agent_memory/pitfalls.md`, `agent_memory/handoffs/`
- **Worker, Reviewer, and Handoff protocols** -> `docs/agents/worker-protocol.md`, `docs/agents/reviewer-protocol.md`, `docs/agents/handoff-protocol.md`
- **Locked hackathon decisions & demo kit** -> `docs/handoff/design_brief.md`, `docs/handoff/submission_kit.md`
- **Specs, plans, tickets, ADRs, and Gate 3 mockup** -> `docs/superpowers/`, `docs/tickets/`, `docs/decisions/`, `docs/design/`
