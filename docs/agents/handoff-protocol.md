# Handoff Protocol

## When to Write a Handoff
- **Lead Orchestrator (LO):** After **every completed ticket** AND whenever LO context approaches **50%**.
- **Coding Workers:** Upon completing or blocking on a ticket.

## File Naming (Philippine Time, UTC+8)
- LO: `agent_memory/handoffs/lead-orchestrator-<YYYY-MM-DDTHHMM>PHT.md`
- Worker: `agent_memory/handoffs/<worktree>-<YYYY-MM-DDTHHMM>PHT.md`

## Required Sections (Markdown)
1. **Timestamp (PHT) & Branch/Commit**
2. **Completed Since Last Handoff** (with verification command outputs)
3. **Current State & Active Worktrees** (cross-checked with `agent_memory/fleet_status.md`)
4. **Open Decisions / Blockers / Next Exact Step**
5. **New Pitfalls Logged** (references to `agent_memory/pitfalls.jsonl` if any)
