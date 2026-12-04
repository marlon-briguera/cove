# Cove Design Specification — Locked Real-Time Coverage Plans for QNX 8.0

- **Date:** 2026-12-04
- **Status:** Approved (Gate 2)
- **Product / CLI Name:** `cove` (`python3 -m cove` / `cove`)
- **Hackathon Context:** QNX Global Hackathon (`SOL-04`, deadline `2026-12-15T19:00:00Z`, 18.0h build cap, 6.0h artifact reserve)

---

## 1. Problem, Scope & Non-Goals

### Problem
When a team edits code inside a `#ifdef __QNX__` block and runs Linux `gcov` in CI, Linux compiles out the QNX branch and reports a green build while zero target lines execute. Existing QNX tools such as `qshim` interpose `/dev/*` to inject faults and replay device traces, which validates resilience rather than proving which QNX source lines executed.

### In-Scope (MVP)
- Boot a minimal QNX 8.0 x86_64 IFS (`build/cove-x86_64.ifs`) inside an ephemeral `qemu-system-x86_64` process on a Linux workstation.
- Run a deterministic seeded C fixture (`fixtures/hal_qnx.c`) twice under a fixed test sequence and relay coverage data through a native user-space `/dev/coverage` QNX resource manager (`ChannelCreate`, `MsgReceive`, `MsgReply`).
- Export checksummed coverage frames over `/dev/ser1` UART by default (with `vtnet` TCP behind `--transport=tcp`).
- Timebox a 90-minute `__gcov_dump` spike; if minimal IFS `libgcov` export fails, switch immediately to `-finstrument-functions` + host `ntox86_64-addr2line` / ELF symbolization over the same `/dev/coverage` frame protocol.
- Enforce dual-harvest determinism: if Harvest 1 and Harvest 2 diverge on any line count, emit `UNSTABLE`, block the drift table, and exit `1`.
- Reconcile stable harvests against `coverage.lock` (sorted JSON + fixture SHA-256) into exactly four drift classes:
  1. `newly-uncovered` (`-`)
  2. `covered-but-expected-zero` (`+`)
  3. `stale` (`~`)
  4. `never-hit QNX-only` (`!`)
- Render both Terraform-style CLI output and one zero-dependency, self-contained HTML drift report (`out/report.html`) from a single `PlanResult` model, including copyable CLI reproduction/fix commands and a disclosed `?demo=1` offline fixture path.
- Support `cove apply` (updates `coverage.lock` after saving `coverage.lock.bak`) and `cove undo` (restores `coverage.lock.bak`).

### Explicit Non-Goals (Cut List)
- No Rust or LLVM `profraw` parsing.
- No custom `virtio-serial` IFS drivers.
- No non-deterministic live/multi-threaded workload coverage (fail-closed `UNSTABLE` by design).
- No interactive web backend or live dashboard server beyond optional local static file serving (`cove serve`).
- No physical hardware boards (x86_64 QEMU only).
- No fault injection or device trace replay (stays in `qshim`'s domain).

### Standing Infrastructure & Format Guardrails
- **Never touch existing Docker containers or KVM/libvirt VMs.** Cove spawns only its own ephemeral `qemu-system-x86_64 -nographic -no-reboot` processes with hard timeouts.
- Write all temporary files strictly under `.scratch/` (never `/tmp`).
- Use Markdown (`.md`) for all human/AI-authored artifacts (tickets, specs, plans, handoffs, pitfalls, ADRs). Use JSON only for machine-parsed artifacts (`coverage.lock`, harvest fixtures).

### Tech Stack

| Layer | Language / Technology | Key Tools & Libraries | Notes |
| :--- | :--- | :--- | :--- |
| **Host CLI, Runner, Reconciler & Renderer** (`src/cove/`) | **Python 3.11+** (local: `3.13.9`) | Standard library only (`argparse`, `dataclasses`, `subprocess`, `socket`, `zlib`, `base64`, `hashlib`, `json`, `html`, `http.server`, `pathlib`) | Zero third-party runtime dependencies; installs via `pyproject.toml` (`setuptools`). |
| **QNX Target Resource Manager & Fixtures** (`qnx_agent/`, `fixtures/`) | **C11** | QNX SDP 8.0 (`qcc -Vgcc_ntox86_64`, `mkifs`), `<sys/neutrino.h>`, `<sys/dispatch.h>`, `<sys/iofunc.h>` | Native user-space `/dev/coverage` (`ChannelCreate` / `MsgReceive` / `MsgReply`); `__gcov_dump` spike with `-finstrument-functions` fallback. |
| **Host Symbolization** | QNX SDP 8.0 host binaries | `ntox86_64-gcov` (gcov path) or `ntox86_64-addr2line` (PC fallback path) | Invoked from `symbolizer.py` with explicit `argv` lists; scratch files strictly under `.scratch/`. |
| **Target Emulator** | **QEMU** (`qemu-system-x86_64`) | `-nographic -no-reboot`, `/dev/ser1` UART (default) or `vtnet` TCP (`--transport=tcp`) | Ephemeral per-run child process with 15s hard timeout; never touches Docker or KVM VMs. |
| **Static HTML Report** (`out/report.html`, `docs/design/mockup.html`) | **HTML5 + inline CSS + vanilla JS** | Zero frameworks, zero bundlers, zero external CDN/font requests | Self-contained offline file; visual design & Gate 3 mockup exclusively by **Claude Opus 5.5 + Astra 6.2**. |
| **Build, Scripts & Tests** | **GNU Make**, **Bash**, **pytest** | `Makefile` (`check-fast`, `check-full`, `demo-smoke`, `build-ifs`), `scripts/build_ifs.sh`, `tests/unit/`, `tests/integration/` | Strict TDD (`Red -> Green -> Refactor`). |

---

## 2. End-to-End Architecture

```mermaid
flowchart LR
    A["Seeded C Fixture\n(fixtures/hal_qnx.c\nin QNX 8.0 x86_64 IFS)"] -->|"MsgSend / MsgReceive\n(GCOV_CHUNK or RECORD_PC + FLUSH)"| B["/dev/coverage\nNative QNX resmgr\n(qnx_agent/coverage_resmgr.c)"]
    B -->|"@@COVE_START@@ ... CRC32 ... @@COVE_END@@\n/dev/ser1 (default) or vtnet TCP"| C["Host QEMU Runner\n(src/cove/runner.py)\nRuns 1 & 2"]
    C --> D["Host Symbolizer & Preprocessor Scanner\n(src/cove/symbolizer.py)"]
    E["coverage.lock\n(Desired State)"] --> F["Reconciliation Engine\n(src/cove/planner.py)"]
    D -->|"Harvest 1 == Harvest 2"| F
    G["Disclosed ?demo=1 Fixtures\n(src/cove/demo.py)"] -.->|"--demo (same schema)"| F
    F --> H["CLI & Static HTML Renderer\n(src/cove/render.py)"]
```

### Target-to-Host Unified Framed Protocol (Approach 1)
To decouple host tooling from the 90-minute `__gcov_dump` spike, `/dev/coverage` always mediates target export using one fixed wire envelope:

```text
@@COVE_START@@
VERSION=1
MODE=gcov|pc
SEQ=<run_id>
PAYLOAD_BASE64=<base64-encoded binary or newline records>
CRC32=<8-hex-char CRC32 over decoded payload>
@@COVE_END@@
```

- **QNX Resource Manager (`qnx_agent/coverage_resmgr.c`):**
  - Registers `/dev/coverage` in user space using `ChannelCreate` / `MsgReceive` / `MsgReply` (or QNX `resmgr_attach` backed by a native channel/message loop) with a bounded fixed RAM ring/buffer (no guest disk writes).
  - Accepts `RECORD_PC` (64-bit call-site/line PCs from `-finstrument-functions`), `GCOV_CHUNK` (raw `.gcda` bytes from `__gcov_dump` / `/dev/shmem`), and `FLUSH` (atomically writes one framed `@@COVE_START@@ ... @@COVE_END@@` block to `/dev/ser1` or configured `vtnet` socket, then signals exit).
- **90-Minute `__gcov_dump` Spike Contract:**
  - Timeboxed to 90 minutes as the first target ticket.
  - Succeeds only if a minimal x86_64 IFS emits valid `.gcda` bytes through `/dev/coverage` that `ntox86_64-gcov` decodes into exact line hit counts across two consecutive QEMU runs.
  - If blocked at minute 90, record an ADR in `docs/decisions/` and activate the `-finstrument-functions` + `ntox86_64-addr2line` backend over the exact same `/dev/coverage` frame protocol.

---

## 3. Component Seams & Data Contracts

### 3.1 Canonical Data Structures (`src/cove/models.py`)
- **`Harvest`:**
  - `mode: Literal["gcov", "pc", "demo"]`
  - `fixture_sha256: str`
  - `lines: dict[str, dict[int, int]]` (normalized relative POSIX path -> `{1-based line_no: hit_count}`)
- **`Lockfile` (`coverage.lock`, sorted JSON):**
  ```json
  {
    "schema_version": 1,
    "fixture_sha256": "<sha256>",
    "files": {
      "fixtures/hal_qnx.c": {
        "qnx_only_lines": [42, 43, 44],
        "expected": {
          "18": 1,
          "42": 1,
          "55": 0
        }
      }
    }
  }
  ```
- **`DriftItem`:**
  - `drift_class: Literal["newly-uncovered", "covered-but-expected-zero", "stale", "never-hit-qnx-only"]`
  - `file: str`
  - `line: int`
  - `expected: int | None`
  - `observed: int | None`
  - `qnx_only: bool`
  - `source_text: str`
- **`DivergenceItem`:**
  - `file: str`, `line: int`, `run1: int`, `run2: int`
- **`PlanResult`:**
  - `verdict: Literal["PASS", "DRIFT", "UNSTABLE"]`
  - `exit_code: Literal[0, 1]`
  - `demo_mode: bool`
  - `run1_total_hits: int`, `run2_total_hits: int`
  - `qnx_only_hit: int`, `qnx_only_total: int`, `qnx_only_lock_hit: int`
  - `divergences: list[DivergenceItem]`
  - `drifts: list[DriftItem]`
  - `files: list[FileSummary]`
  - `repro_command: str`

### 3.2 Module Responsibilities
1. **`src/cove/runner.py` (QEMU Boot Harness & Frame Parser):**
   - Spawns `qemu-system-x86_64` via explicit `argv` list (`-nographic`, `-no-reboot`, `-m 256`, `-kernel`/`-drive` for IFS, `-serial stdio` or `-netdev` for `--transport=tcp`), never `shell=True`.
   - Enforces `--timeout` (default `15` seconds). Terminates child process cleanly on timeout or completion.
   - Extracts `@@COVE_START@@` ... `@@COVE_END@@`, verifies `CRC32`, discards interleaved QNX kernel boot logs, and retains the last 15 raw serial lines for diagnostics on failure.
2. **`src/cove/symbolizer.py` (Decoder & Preprocessor Scanner):**
   - **C Preprocessor Scanner:** Directly scans target `.c` files for `#ifdef __QNX__`, `#ifdef __QNXNTO__`, `#if defined(__QNX__)`, `#if defined(__QNXNTO__)` (tracking `#else` / `#elif` / `#endif` nesting) to produce the deterministic set of QNX-only executable source lines.
   - **Backend Decoders:** Converts `MODE=gcov` via `ntox86_64-gcov` (writing scratch artifacts only inside `.scratch/`) or `MODE=pc` via `ntox86_64-addr2line -e <elf> -f -C` into a canonical `Harvest`.
3. **`src/cove/planner.py` (Dual-Harvest & 4-Class Reconciler):**
   - **Determinism Gate:** Compares `harvest_1.lines` and `harvest_2.lines` across the union of all files and lines. Any mismatch yields `verdict="UNSTABLE"`, `exit_code=1`, populated `divergences`, and empty `drifts` (drift diff blocked).
   - **4-Class Drift Rules (strictly 4 classes, fail-closed):**
     - `stale` (`~`): Entry exists in `coverage.lock` for a file or line no longer present in the scanned source.
     - `never-hit-qnx-only` (`!`): Executable line inside a QNX-only preprocessor block has `observed == 0` (whether in `coverage.lock` or in a newly added source file).
     - `newly-uncovered` (`-`): Non-QNX-only line with `expected > 0` and `observed == 0`, OR an untracked non-QNX-only executable line in a newly added file with `observed == 0`.
     - `covered-but-expected-zero` (`+`): Line with `expected == 0` in `coverage.lock` and `observed > 0`.
   - **Precedence:** If a QNX-only line has `expected > 0` and `observed == 0`, classify it as `never-hit-qnx-only` (`!`) so every missed QNX-only line surfaces in the highest-priority class without double-counting.
   - **Lockfile Mutations:**
     - `apply_lockfile(harvest, lock_path)`: copies existing `coverage.lock` to `coverage.lock.bak`, then writes updated sorted JSON (`indent=2, sort_keys=True`).
     - `undo_lockfile(lock_path)`: restores `coverage.lock.bak` over `coverage.lock` (exits non-zero with clear message if no backup exists).
4. **`src/cove/demo.py` (Disclosed `?demo=1` Fixture Loader):**
   - Loads `fixtures/harvest_run1.json`, `fixtures/harvest_run2.json`, and `fixtures/coverage.lock` (plus optional `--demo-unstable` fixture to demonstrate `UNSTABLE`) and passes them through the exact same `planner.reconcile()` and `render` pipeline with `demo_mode=True`.
5. **`src/cove/render.py` (CLI & Standalone HTML Report Renderer):**
   - **CLI Output:** Prints top verdict banner (`PASS`, `DRIFT`, or `UNSTABLE`), dual-harvest summary (`[run 1/2] N hits`, `[run 2/2] N hits`), QNX-only coverage percentage & delta vs lock, Terraform-style diff lines (`-`, `+`, `~`, `!`), path to generated HTML report, and exit code.
   - **Standalone HTML Report (`out/report.html`):**
     - Single zero-dependency file (inline CSS + minimal inline JS; no external fonts/CDNs/fetches).
     - Escapes all file paths, source code lines, and diagnostics via `html.escape(..., quote=True)`.
     - Displays permanent `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner whenever `demo_mode=True` OR when opened with `?demo=1` query parameter.
     - Embeds copyable top-level reproduction command, per-file `cove plan --file <path>` buttons, and `cove apply` / `cove undo` hints.
     - **Visual Design Ownership:** The exact visual layout, palette tokens (`#F8FAFC`, `#E2E8F0`, `#1D4ED8`, semantic `#15803D`/`#854D0E`/`#B91C1C`), typography, KPI cards, zero-baseline horizontal bar chart, filter chips, and `UNSTABLE` state presentation will be locked in **Gate 3 (`docs/design/mockup.html`) exclusively by Claude Opus 5.5 and Astra 6.2**.
6. **`src/cove/__main__.py` (CLI Interface):**
   - `cove plan [--ifs <path>] [--lock <path>] [--html <path>] [--file <path>] [--transport ser1|tcp] [--timeout 15] [--debug-serial] [--demo] [--demo-unstable]`
   - `cove apply [--ifs <path> | --demo] [--lock <path>]`
   - `cove undo [--lock <path>]`
   - `cove serve [--dir out] [--port 8080]` (lightweight stdlib static server for Tier 2 local demo)

---

## 4. Error Handling & Fail-Closed Behavior

| Failure Mode | Detection | Behavior & Exit Code |
| :--- | :--- | :--- |
| QEMU boot timeout (`>15s`) | `subprocess.TimeoutExpired` | Kill ephemeral QEMU process, print `ERR_QEMU_TIMEOUT`, last 15 serial lines, copyable `cove plan --debug-serial` & `--demo` hint, **exit `2`**. |
| Dropped `/dev/ser1` frame or bad `CRC32` | Missing markers or CRC mismatch | Print `ERR_FRAME_CORRUPT`, last 15 serial lines, retry command, **exit `2`**. |
| `vtnet` TCP connection refused | Socket/connect error | Print `ERR_TCP_TRANSPORT`, diagnostic hint, **exit `2`**. |
| Dual-harvest mismatch | `harvest_1 != harvest_2` | Emit `UNSTABLE`, list every divergent `file:line (run1=X, run2=Y)`, write HTML with dimmed diff table, **exit `1`**. |
| Any of the 4 drift classes detected | `len(drifts) > 0` | Emit `DRIFT`, print Terraform-style diff, write HTML report, **exit `1`**. |
| Missing `coverage.lock.bak` on `undo` | File absent | Print actionable error, **exit `2`**. |

Live mode **never** silently falls back to `?demo=1` on failure.

---

## 5. Seeded Fixture Suite & Verification Gates

### Seeded C Fixture (`fixtures/hal_qnx.c`)
A deterministic C program with zero random/time-dependent branches under normal seed (plus an explicit `--flaky` / `COVE_FLAKY_SEED=1` trigger for the `UNSTABLE` demo) exercising all four drift states:
- Standard cross-platform functions (hit on both Linux and QNX).
- `#ifdef __QNX__` IPC/recovery branches: one hit on QNX, one intentionally unexecuted (`never-hit-qnx-only`), one expected-hit line dropped (`newly-uncovered`), one expected-zero debug branch hit (`covered-but-expected-zero`), plus one removed line in `fixtures/coverage.lock` (`stale`).

### Verification & OMTM Acceptance Criteria
- **`make check-fast` (<10s, no QEMU required):**
  - `python3 -m compileall -q src tests`
  - Full `tests/unit/` suite covering preprocessor scanner (nested `#ifdef __QNX__`/`#else`/`#endif`), frame/CRC32 parser with interleaved kernel logs, symbolizer normalization, dual-harvest `UNSTABLE` detection, all 4 drift classes + precedence + newly-added files, `apply`/`undo` lockfile roundtrip, HTML escaping & `?demo=1` banner, and CLI exit codes (`0`, `1`, `2`).
  - `make demo-smoke` completes in `<2s` and verifies all 4 drift classes plus `UNSTABLE`.
- **`make check-full` (Live QNX 8.0 x86_64 QEMU):**
  - Runs `check-fast` + `scripts/build_ifs.sh` + `tests/integration/`:
    1. 100% detection across all 4 drift classes on `fixtures/hal_qnx.c` inside QNX 8.0 x86_64 QEMU.
    2. 0 false `UNSTABLE` verdicts across 10 consecutive QEMU runs.
    3. 100% catch rate (`UNSTABLE`, exit `1`) on injected mismatch runs.
    4. Warm-IFS single dual-harvest check completes in `<10s` (hard timeout `15s`).
