# Gate 3 Design Brief — Cove Standalone HTML Coverage Drift Report

You are designing a **standalone, zero-dependency, interactive HTML5 mockup** for **Cove** (`cove` — Locked Real-Time Coverage Plans for QNX 8.0 x86_64 CI, QNX Global Hackathon).

> **Authorization:** You are explicitly authorized by the user for Gate 3 UI mockup creation (Gate 3 panel: **Claude Opus 5.5, Sol 6.2, and Gemini 4 Neon High**; Sol 6.2 replaces Astra 6.2).

## Required Reading (Read Before Designing)
1. `docs/handoff/design_brief.md` (Section 3: Visual Design Seed & Color Slots)
2. `docs/superpowers/specs/2026-12-04-cove-design.md` (Sections 1–3: Data contracts, 4 drift classes, `?demo=1` mode, copyable CLI commands)
3. Consult your installed UX/UI & branding skills: `logo-design`, `color-harmony`, `ux-interaction-design`, `dashboard-and-dataviz`, `better-accessibility`, `better-typography`, `impeccable`. In your final reply, explicitly list every `SKILL.md` you loaded and confirm whether any failed to load.

## Brand Logo Requirement (`logo-design` skill)
- Apply `logo-design` principles (Form Before Color, Think Small, Negative Space, Vector Gridding) to design an **original inline SVG brand mark + compact wordmark lockup** for **Cove** in the header (and matching inline SVG favicon via `data:image/svg+xml`).
- Must stay crisp and recognizable at `24px`–`32px` in **both Light and Dark modes** using `currentColor` / CSS custom properties.

## Dark Mode & Theme Toggle Requirement
- Provide a full, intentional **Dark Mode** alongside Light Mode, with a keyboard-accessible **Light / Dark theme toggle** in the top bar (and `prefers-color-scheme` support with explicit user override).
- Maintain WCAG 2.2 AA contrast in **both** Light and Dark modes (e.g., deep slate dark canvas `#0B1120` / `#0F172A`, elevated cards `#1E293B`, crisp light ink `#F1F5F9` / `#CBD5E1`, accessible Blueprint Blue accent `#60A5FA` / `#3B82F6`, and high-contrast dark-mode semantic badges for `[PASS]`, `[WARN]`, `[FAIL]`/`[DRIFT]`/`[UNSTABLE]`).

## Hard Technical Constraints
- **Single self-contained HTML file** (inline `<style>` + inline vanilla ES6 `<script>`). **Zero** external CDNs, external Google Fonts, external JS/CSS, or network requests. Use crisp system UI + monospace font stacks.
- **No modifications to any other file** — write ONLY your assigned output HTML path.
- **WCAG 2.2 AA contrast & accessibility**: semantic landmarks, keyboard-focusable controls, `aria-pressed` / `aria-live`, color always paired with text badges and icons (never color alone).

## Palette & Visual System (from `design_brief.md`)
- **Canvas & Surfaces (60-30-10):**
  - 60% Chalk-White canvas `#F8FAFC`
  - 30% Cool Slate cards/gutters `#E2E8F0` / `#FFFFFF` elevated cards with subtle `#CBD5E1` borders
  - 10% Blueprint Blue interactive accent `#1D4ED8` (analogous Steel Teal `#0E7490`, Slate Indigo `#3730A3`)
- **Ink:** Deep Navy `#0F172A` primary, `#334155` secondary, `#475569` muted/borders
- **Semantic Status (never reuse Blueprint Blue for status):**
  - `[PASS]` Forest Green `#15803D` on `#F0FDF4`
  - `[WARN]` / Stale Burnt Ochre `#854D0E` on `#FEFCE8`
  - `[FAIL]` / `[DRIFT]` / `[UNSTABLE]` Crimson `#B91C1C` on `#FEF2F2`

## Required Content & Interactive States
Include a compact top-right **Mockup State Preview Switcher** (clearly labeled as preview controls) so the reviewer can click through all states in one file:
1. **`DRIFT` (Default landing state):**
   - Top verdict banner (`[DRIFT]`, `Exit 1`, `QNX-only coverage: 84.0% (-6.0 pp vs lock) | 4 drift items`) + dual-harvest confirmation pill (`Run 1: 142 hits == Run 2: 142 hits`).
   - **4 KPI Cards** with units and lockfile deltas:
     1. `QNX-Only Hit` (e.g., `42/50 lines`, `-3 vs lock`)
     2. `Drift Items` (`4 total`, `1 never-hit QNX-only`)
     3. `Dual-Harvest Status` (`MATCHED`, `142 == 142 hits`)
     4. `Lockfile Baseline` (`coverage.lock`, `SHA-256: 9f3a...c21e`)
   - **Flat Horizontal Bar Chart** with explicit **zero baseline** comparing covered vs. total lines per file (`fixtures/hal_qnx.c`, `qnx_agent/coverage_resmgr.c`, `fixtures/ipc_watchdog.c`) — no pie charts, no 3D effects.
   - **Source Drift Inspector** with clickable filter chips: `All (4)`, `Never-Hit QNX-Only (!) (1)`, `Newly Uncovered (-) (1)`, `Covered-But-Expected-Zero (+) (1)`, `Stale (~) (1)`.
   - Realistic C code view for `fixtures/hal_qnx.c` showing `#ifdef __QNX__` blocks, line numbers, lockfile expectation vs. observed hit count, text badges (`[!]`, `[-]`, `[+]`, `[~]`), and a copyable `cove plan --file fixtures/hal_qnx.c` button.
   - **Copyable CLI Action Bar:** top-level reproduction command (`cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/report.html`), plus `cove apply` and `cove undo` hints with working copy-to-clipboard feedback.
2. **`UNSTABLE` State:**
   - Prominent Crimson `#B91C1C` `[UNSTABLE]` banner (`Exit 1 — Dual-harvest mismatch detected; drift diff blocked`).
   - Side-by-side Run 1 vs. Run 2 divergence table (e.g., `fixtures/hal_qnx.c:88 | Run 1: 2 hits | Run 2: 1 hit`).
   - Drift diff table explicitly dimmed and locked (`pointer-events: none; opacity: 0.45`) with clear explanation.
3. **`PASS` State:**
   - Forest Green `[PASS]` badge with checkmark (`0 drift lines vs coverage.lock`, `Exit 0`).
   - Unchanged files collapsed by default behind an expandable toggle.
4. **Disclosed `?demo=1` Banner Toggle (also auto-enabled if URL has `?demo=1`):**
   - Permanent, unmistakable top disclosure bar reading: `DEMO MODE: CACHED QNX 8.0 FIXTURE` with the reproducible command `python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html`.
