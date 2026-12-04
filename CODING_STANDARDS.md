# Coding Standards & Review Rubric

## 1. General Engineering Rules
- **Strict TDD:** Every behavior change starts with a failing test (`tests/unit/` or `tests/integration/`), then minimal passing code, then refactor. Reject tautological tests (tests that mock away the logic under test or assert only mock call counts).
- **Small, Deep Modules:** Keep each file focused on one responsibility with explicit typed interfaces (`dataclass` / `TypedDict` / `enum.StrEnum`).
- **Format Discipline:** Use Markdown (`.md`) for all human/AI-authored artifacts (tickets, handoffs, specs, plans, ADRs, protocols). Use JSON/JSONL strictly for machine-consumed data (`pitfalls.jsonl`, `coverage.lock`, harvest JSON fixtures).
- **Zero Side Effects on Host Infra:** Never inspect, start, stop, or modify existing Docker containers or KVM/libvirt VMs. Cove QEMU runs must spawn only ephemeral `qemu-system-x86_64` processes with explicit timeouts and clean termination.
- **Scratch Discipline:** Place temporary scratch files only inside `.scratch/` (gitignored). Never write temporary files to `/tmp`.

## 2. Python Host Code (`src/cove/`, `tests/`)
- **Runtime:** Python 3.11+ standard library only for core runtime (zero heavy third-party runtime dependencies).
- **Typing & Clarity:** Type-annotate all public functions and data structures. Use `pathlib.Path` for paths and `subprocess.run([...], check=..., timeout=...)` with explicit argument lists (never `shell=True`).
- **Determinism:** Sort JSON keys (`sort_keys=True`) when writing `coverage.lock` so Git diffs remain minimal and deterministic.
- **Fail Closed:** Divergent dual harvests return `UNSTABLE` and exit code `1`. Boot timeouts, dropped serial frames, or corrupt checksums exit non-zero with diagnostic tail logs (never silently fall back to `?demo=1` in live mode).
- **HTML Security:** Escape all source lines, file paths, and error strings when rendering the standalone HTML report. No external CDN scripts or network calls required at report view time.

## 3. Native QNX 8.0 C Code (`qnx_agent/`, `fixtures/`)
- **Target:** QNX SDP 8.0 x86_64 (`qcc -Vgcc_ntox86_64`), C11, `-Wall -Wextra -Werror`.
- **Resource Manager Discipline:** Run `/dev/coverage` in user space using native QNX IPC (`ChannelCreate`, `MsgReceive`, `MsgReply`). Use bounded fixed-size RAM buffers with explicit bounds checks; never write to guest disk during harvest.
- **Transport Framing:** Wrap exported coverage payloads between `@@COVE_START@@` and `@@COVE_END@@` markers with a checksum so host parsing rejects interleaved kernel boot logs.

## 4. Independent Reviewer Rubric
Every branch (`wt/<slug>`) must be reviewed in a fresh read-only session against `git diff main...wt/<slug>`:
1. **Spec & Ticket Fidelity:** Matches acceptance criteria and locked decisions in `docs/handoff/design_brief.md` and the approved spec.
2. **Test Quality:** Real assertions on behavior and edge cases; no fake/tautological tests; `make check-fast` (and `make check-full` where applicable) green.
3. **Security & Boundaries:** No `shell=True`, no unescaped HTML, no `/tmp` writes, no QNX licenses/secrets, no Docker/KVM touches.
4. **Structured Output:** Report findings as `file:line | rule | evidence | remediation`, ending with `APPROVED` or `CHANGES_REQUESTED`.
