# Coding Worker Protocol

1. **Before Coding:** Read `AGENTS.md`, `CODING_STANDARDS.md`, `GLOSSARY.md`, your ticket in `docs/tickets/`, and scan `agent_memory/pitfalls.md` for relevant scopes.
2. **Worktree Isolation:** Work strictly inside your assigned worktree (`.worktrees/wt-<slug>`) on branch `wt/<slug>`. Never edit `main` directly.
3. **Strict TDD:** Follow Red -> Green -> Refactor. Commit or verify a failing test before writing production code.
4. **Infrastructure Safety:** Never touch existing Docker containers or KVM VMs. Place any scratch files in `.scratch/`, never `/tmp`.
5. **Verification:** Run `make check-fast` (and `make check-full` when the ticket touches QNX/QEMU) before reporting completion.
6. **Pitfalls & Handoff:** Append any non-obvious failure/workaround as a `## [<scope>]` section in `agent_memory/pitfalls.md` and write `<worktree>-<YYYY-MM-DDTHHMM>PHT.md` in `agent_memory/handoffs/` upon completion or if blocked.
