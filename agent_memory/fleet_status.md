# Fleet Status

Updated: 2026-12-05 00:36 PHT

## Phase
- **Current Phase:** Step 6 — **`T-001` through `T-007` ALL MERGED ON `main`** (0 open worktrees; waiting for user go-ahead when Opus 5.5 credit refreshes to finalize Gate 3 `docs/design/mockup.html` and run **T-008**!)
- **Gate 3 Status:** Deferred-in-parallel — Sol 6.2 & Gemini 4 Neon (High) Dark Mode + Logo mockups ready; awaiting Opus 5.5 quota refresh to add Dark Mode + Logo to `docs/design/mockup-opus-5-5.html` and finalize `docs/design/mockup.html` before `T-008`.
- **Locked Product/CLI Name:** `cove`
- **Hard Boundaries:** Markdown-first for human/AI docs; zero touches to existing Docker containers or KVM VMs; scratch strictly under `.scratch/`.

## Active Worktrees & Tickets
| Ticket | Worktree / Branch | Owner | State | Reviewer Verdict | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **T-001** | *(merged `11942b8`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | 39/39 unit tests |
| **T-002** | *(merged `334891b`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | 42/42 unit tests |
| **T-003** | *(merged `96d342b`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | 26/26 unit tests |
| **T-004** | *(merged `0bc5e23`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | 46/46 unit tests + `make demo-smoke` green |
| **T-005** | *(merged `5b708a9`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | QNX 8.0 `/dev/coverage` + `__gcov_dump` spike PASS + `mkifs` |
| **T-006** | *(merged `3100f9f`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | Host QEMU runner, QNX symbolizer, live `--ifs` CLI, `collector_hooks` destructor (275 unit + 3/3 integration) |
| **T-007** | *(merged `9f24ba5`)* | DeepSeek-V4.1-Flash | `done` | `APPROVED` (Sol 6.2) | Live QNX 8.0 QEMU OMTM suite: `<10s` 4-class drift, 10-run 0 false UNSTABLE, flaky catch, live `[PASS]` roundtrip (303 unit + 9/9 integration) |
| **T-008** | `wt/t008-final-html-polish` | — | `blocked-on-gate3` | — | Awaits user go-ahead + Opus 5.5 credit refresh to finalize `docs/design/mockup.html` |
