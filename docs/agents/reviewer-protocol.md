# Independent Read-Only Reviewer Protocol

1. **Isolation & Opposing Goal:** Run in a fresh read-only session. Inspect only `git diff main...wt/<slug>`, the ticket in `docs/tickets/`, `CODING_STANDARDS.md`, `GLOSSARY.md`, and the approved spec—never the worker's rationalizations.
2. **Checklist:**
   - Acceptance criteria & locked decisions satisfied.
   - Real TDD tests covering happy path, edge cases, and failure modes (zero tautological/fake tests).
   - Security & infra boundaries respected (no `shell=True`, escaped HTML, no `/tmp` writes, no secrets/QNX licenses, no Docker/KVM touches).
   - Verification gates (`make check-fast` / `make check-full`) passing.
3. **Structured Findings:** Emit every issue as:
   `file:line | rule broken | evidence | remediation`
4. **Verdict:** End with an explicit `APPROVED` or `CHANGES_REQUESTED`.
