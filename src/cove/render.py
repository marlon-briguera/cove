"""Terraform-style CLI plan and the zero-dependency, escaped HTML report."""

from __future__ import annotations

import html
import shlex
from collections import Counter
from urllib.parse import quote

from cove.models import DivergenceItem, DriftItem, PlanResult

_SYMBOL = {
    "newly-uncovered": "-",
    "covered-but-expected-zero": "+",
    "stale": "~",
    "never-hit-qnx-only": "!",
}
_FILTER_LABELS = {
    "never-hit-qnx-only": "Never-Hit QNX-Only",
    "newly-uncovered": "Newly Uncovered",
    "covered-but-expected-zero": "Covered-But-Expected-Zero",
    "stale": "Stale",
}


def _escaped(value: object) -> str:
    return html.escape(str(value), quote=True)


def _hits(count: int) -> str:
    return f"{count} hit" if count == 1 else f"{count} hits"


def _coverage(result: PlanResult) -> str:
    if result.qnx_only_total == 0:
        return "QNX-only coverage: n/a"
    current = 100 * result.qnx_only_hit / result.qnx_only_total
    locked = 100 * result.qnx_only_lock_hit / result.qnx_only_total
    return f"QNX-only coverage: {current:.1f}% ({current - locked:+.1f} pp vs lock)"


def _drift_label(drift: DriftItem) -> str:
    if drift.drift_class == "stale":
        return f"expected {drift.expected}, line no longer in source"
    if drift.drift_class == "covered-but-expected-zero":
        return f"expected 0, observed {drift.observed}"
    if drift.drift_class == "never-hit-qnx-only":
        return f"expected {drift.expected}, observed 0; QNX-only, never hit"
    return f"expected {drift.expected}, observed {drift.observed}"


def _drift_line(drift: DriftItem) -> str:
    line = f"  {_SYMBOL[drift.drift_class]} {drift.file}:{drift.line}  {_drift_label(drift)}"
    source = drift.source_text.strip()
    return f"{line}  {source}" if source else line


def _drift_tally(result: PlanResult) -> str:
    counts = {name: 0 for name in _SYMBOL}
    for drift in result.drifts:
        counts[drift.drift_class] += 1
    return f"{len(result.drifts)} drift items: " + ", ".join(
        f"{count} {name}" for name, count in counts.items()
    )


def render_cli(result: PlanResult, report_path: str | None = None) -> str:
    """One terminal plan: verdict, dual harvest, QNX-only coverage, diff lines, exit."""
    lines = [f"[{result.verdict}]  {_coverage(result)}"]
    if result.demo_mode:
        lines.append(
            "  DEMO MODE: CACHED QNX 8.0 FIXTURE — replayed harvests, no live target run"
        )
        if result.repro_command:
            lines.append(f"  repro: {result.repro_command}")
    lines += [
        "",
        f"[run 1/2] {result.run1_total_hits} hits",
        f"[run 2/2] {result.run2_total_hits} hits",
        "",
    ]

    if result.verdict == "UNSTABLE":
        lines += [
            f"  ! {item.file}:{item.line}  run1={item.run1}, run2={item.run2}"
            for item in result.divergences
        ]
        lines += [
            "",
            f"{len(result.divergences)} divergent lines; drift diff blocked until both "
            "harvests agree.",
        ]
    elif result.drifts:
        lines += [_drift_line(drift) for drift in result.drifts]
        lines += ["", _drift_tally(result)]
    else:
        lines += ["0 drift lines vs coverage.lock"]

    if report_path is not None:
        lines += [f"HTML report: {report_path}"]
    lines += [f"Exit {result.exit_code}"]
    return "\n".join(lines) + "\n"


_STYLE = """\
:root {
  color-scheme: light dark;
  --canvas: light-dark(#F8FAFC, #0B1120);
  --bar: light-dark(#FFFFFF, #0F172A);
  --surface: light-dark(#FFFFFF, #1E293B);
  --slate: light-dark(#E2E8F0, #283548);
  --slate-soft: light-dark(#F1F5F9, #0F172A);
  --border: light-dark(#CBD5E1, #334155);
  --border-strong: light-dark(#64748B, #7C8BA1);
  --ink: light-dark(#0F172A, #F1F5F9);
  --ink-2: light-dark(#334155, #CBD5E1);
  --ink-3: light-dark(#475569, #94A3B8);
  --inverse-bg: light-dark(#0F172A, #F1F5F9);
  --inverse-ink: light-dark(#FFFFFF, #0B1120);
  --well-bg: light-dark(#0F172A, #0B1120);
  --well-ink: #E2E8F0;
  --accent: light-dark(#1D4ED8, #60A5FA);
  --accent-tint: light-dark(#EFF6FF, #172554);
  --selection: light-dark(#BFDBFE, #1E3A8A);
  --teal: light-dark(#0E7490, #2CC4DC);
  --indigo: light-dark(#3730A3, #A5B4FC);
  --qnx-tint: light-dark(#EEF2FF, #222A4A);
  --pass: light-dark(#15803D, #4ADE80);
  --pass-bg: light-dark(#F0FDF4, #052E16);
  --pass-line: light-dark(#BBF7D0, #166534);
  --warn: light-dark(#854D0E, #FBBF24);
  --warn-bg: light-dark(#FEFCE8, #2B1D07);
  --fail: light-dark(#B91C1C, #F87171);
  --fail-bg: light-dark(#FEF2F2, #2A0F14);
  --fail-line: light-dark(#FECACA, #7F1D1D);
  --pass-solid: #15803D;
  --fail-solid: #B91C1C;
  --on-solid: #FFFFFF;
  --logo-tide: var(--accent);
  --mono: ui-monospace, "SF Mono", "Cascadia Code", Menlo, Consolas, monospace;
}
:root[data-theme="light"] { color-scheme: light; }
:root[data-theme="dark"] { color-scheme: dark; }

*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--canvas); color: var(--ink);
       font: 1rem/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
       caret-color: var(--accent); }
::selection { background: var(--selection); color: var(--ink); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
h1, h2, h3, p, dl, dd { margin: 0; }
h2 { font-size: 1.25rem; line-height: 1.3; letter-spacing: -.01em; }
h3 { font-size: .9375rem; line-height: 1.35; }
a { color: var(--accent); text-underline-offset: .18em; }
code, .mono { font-family: var(--mono); overflow-wrap: anywhere; }
.wrap { max-width: 85rem; margin-inline: auto; padding-inline: clamp(1rem, 3vw, 2rem); }
.sr-only { position: absolute; width: 1px; height: 1px; margin: -1px;
           overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.skip { position: absolute; z-index: 5; left: 1rem; top: 1rem; padding: .5rem .875rem;
        background: var(--inverse-bg); color: var(--inverse-ink); border-radius: 6px;
        transform: translateY(-150%); }
.skip:focus { transform: none; }
.icon { width: 1em; height: 1em; flex: none; fill: none; stroke: currentColor;
        stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }

.demo-banner { background: var(--warn-bg); color: var(--warn); border-bottom: 2px solid; }
.demo-inner { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1.25rem;
              padding-block: .75rem; font-size: .875rem; }
.demo-title { display: inline-flex; align-items: center; gap: .5rem;
              font: 800 .875rem/1.3 var(--mono); letter-spacing: .05em; }
.topbar { background: var(--bar); border-bottom: 1px solid var(--border); }
.topbar-inner, .brand, .lockup { display: flex; flex-wrap: wrap; align-items: center; }
.topbar-inner { justify-content: space-between; gap: .75rem 1.5rem; padding-block: .875rem; }
.brand { gap: .5rem .875rem; }
.lockup { gap: .625rem; }
.logo { width: 2rem; height: 2rem; }
.logo-bay, .logo-tide { fill: none; stroke-linecap: round; }
.logo-bay { stroke: currentColor; stroke-width: 3.5; stroke-linejoin: round; }
.logo-tide { stroke: var(--logo-tide); stroke-width: 3; }
.brand-name { font-size: 1.375rem; font-weight: 700; letter-spacing: -.02em;
              text-transform: lowercase; }
.brand-sub { padding-inline-start: .875rem; border-inline-start: 1px solid var(--border);
             font-size: .8125rem; line-height: 1.35; color: var(--ink-3); }
.meta { display: flex; flex-wrap: wrap; gap: .25rem 1.5rem; padding-block: .625rem .75rem;
        border-top: 1px solid var(--slate); font-size: .8125rem; }
.meta div { display: flex; gap: .375rem; min-width: 0; }
.meta dt { color: var(--ink-3); }
button { font: inherit; }
.theme { display: inline-flex; padding: 2px; border: 1px solid var(--border-strong);
         border-radius: 999px; background: var(--canvas); }
.theme button, .chip, .copy {
  display: inline-flex; align-items: center; justify-content: center; gap: .375rem;
  min-height: 2rem; padding: .25rem .75rem; background: var(--surface);
  color: var(--ink-2); border: 1px solid var(--border-strong);
  border-radius: 999px; font-size: .8125rem; font-weight: 600; cursor: pointer;
}
.theme button { border: 0; background: transparent; }
.theme button:hover, .chip:hover, .copy:hover:enabled {
  background: var(--accent-tint); color: var(--accent);
}
.theme button[aria-pressed="true"], .chip[aria-pressed="true"] {
  background: var(--inverse-bg); color: var(--inverse-ink);
}

main { display: grid; gap: 1rem; padding-block: 1.5rem 3rem; }
.verdict { display: grid; grid-template-columns: minmax(0, 1fr) auto;
           gap: 1rem 2rem; align-items: center; padding: 1.5rem 1.75rem;
           border: 1px solid var(--fail-line); border-radius: 14px;
           background: var(--fail-bg); }
.verdict[data-tone="pass"] { background: var(--pass-bg); border-color: var(--pass-line); }
.verdict[data-tone="solid"] { background: var(--fail-solid); border-color: var(--fail-solid);
                             color: var(--on-solid); }
.v-title { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem;
           font-size: 2rem; line-height: 1.15; letter-spacing: -.02em; }
.v-badge { display: inline-flex; align-items: center; gap: .5rem; padding: .25rem .75rem;
           border-radius: 10px; color: var(--on-solid); background: var(--fail-solid);
           font: 800 1em/1.1 var(--mono); letter-spacing: 0; }
.v-badge .icon { width: .82em; height: .82em; }
[data-tone="pass"] .v-badge { background: var(--pass-solid); }
[data-tone="solid"] .v-badge { background: var(--on-solid); color: var(--fail-solid); }
.v-cli { margin-top: .625rem; color: var(--ink-3); font-size: .8125rem; }
.v-lead { max-width: 70ch; margin-top: .75rem; color: var(--ink-2); }
[data-tone="solid"] :is(.v-lead, .v-cli, .pill-label, .v-jump) { color: var(--on-solid); }
[data-tone="solid"] :focus-visible { outline-color: var(--on-solid); }
.v-side { display: flex; flex-direction: column; align-items: flex-end; gap: .5rem; }
.pill-label { font-size: .8125rem; color: var(--ink-3); }
.pill, .exit { display: inline-flex; align-items: center; gap: .5rem; padding: .5rem .875rem;
               background: var(--surface); color: var(--pass); border: 1px solid;
               border-radius: 999px; font: 700 .875rem/1.2 var(--mono); }
[data-tone="solid"] .pill { color: var(--fail); border-color: var(--surface); }
.exit { border: none; border-radius: 8px; background: var(--inverse-bg);
        color: var(--inverse-ink); }
[data-tone="solid"] .exit { background: var(--on-solid); color: var(--fail-solid); }
.v-jump { font-size: .875rem; }

.kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1rem;
        margin: 0; padding: 0; list-style: none; }
.kpi, .panel { min-width: 0; background: var(--surface); border: 1px solid var(--border); }
.kpi { display: grid; align-content: start; gap: .5rem; padding: 1.125rem 1.25rem;
       border-radius: 12px; }
.kpi h3, .bar-value { color: var(--ink-2); }
.kpi-value { font-size: 1.75rem; font-weight: 700; line-height: 1.15;
             letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.kpi-value.mono { font-size: 1.25rem; letter-spacing: 0; }
.kpi-meta, .panel-sub { color: var(--ink-3); font-size: .875rem; }
.grid-2 { display: grid; grid-template-columns: minmax(0, 7fr) minmax(0, 5fr);
          gap: 1rem; align-items: start; }
.panel { padding: 1.25rem 1.5rem 1.5rem; border-radius: 14px; }
.panel-sub { margin-top: .25rem; max-width: 75ch; }
.panel-alert { border-color: var(--fail-line); }

.legend { display: flex; flex-wrap: wrap; gap: .375rem 1rem;
          margin: 1rem 0 .25rem; padding: 0; list-style: none;
          font-size: .8125rem; color: var(--ink-2); }
.legend li { display: inline-flex; align-items: center; gap: .5rem; }
.swatch { width: .875rem; height: .875rem; border-radius: 3px; background: var(--teal); }
.swatch-uncovered { background: var(--slate); border: 1px solid var(--border-strong); }
.swatch-lock { width: 3px; background: var(--ink); }
.coverage-chart { container-type: inline-size; margin-top: .5rem; }
.bars { margin: 0; padding: 0; list-style: none; }
.bar-row, .axis { display: grid; grid-template-columns: minmax(0, 10rem) minmax(0, 1fr) 7rem;
                 gap: .375rem .875rem; align-items: center; }
.bar-row { padding-block: .625rem; }
.bar-label, .bar-value { font-size: .8125rem; font-variant-numeric: tabular-nums; }
.bar-plot { position: relative; height: 1.75rem; }
.bar-plot::before { content: ""; position: absolute; inset-block: -.625rem; left: 0;
                   width: 1px; background: var(--ink-3); }
.bar-total, .bar-cov { position: absolute; inset-block: .25rem; left: 0;
                       border-radius: 0 4px 4px 0; }
.bar-total { background: var(--slate); box-shadow: inset 0 0 0 1px var(--border-strong); }
.bar-cov { background: var(--teal); }
.bar-lock { position: absolute; inset-block: 0; width: 3px; margin-left: -1.5px;
            background: var(--ink); border-radius: 1px; outline: 1px solid var(--surface); }
.tip { position: absolute; bottom: 100%; inset-inline: 0; z-index: 2; width: max-content;
       max-width: 100%; padding: .375rem .625rem; border-radius: 6px;
       background: var(--inverse-bg); color: var(--inverse-ink); font-size: .8125rem;
       font-variant-numeric: tabular-nums; visibility: hidden; }
.bar-plot:not(.tip-dismissed):is(:hover, :focus-visible) .tip { visibility: visible; }
.axis { padding-top: .25rem; font-size: .75rem; color: var(--ink-3);
        font-variant-numeric: tabular-nums; }
.axis-scale { position: relative; height: 1.25rem; }
.axis-tick { position: absolute; transform: translateX(-50%); }
.axis-tick:first-child { transform: none; }
.axis-tick:last-child { transform: translateX(-100%); }
@container (max-width: 32rem) {
  .bar-row, .axis { grid-template-columns: minmax(0, 1fr); }
  .axis > :empty { display: none; }
}

.action { padding-block: .875rem; border-bottom: 1px solid var(--slate); }
.action:last-child { padding-bottom: 0; border-bottom: 0; }
.action p { margin-top: .125rem; color: var(--ink-3); font-size: .875rem; }
.action-command { display: flex; flex-wrap: wrap; align-items: start; gap: .5rem;
                  margin-top: .5rem; }
.cmd { flex: 1 1 16rem; min-width: 0; padding: .5rem .75rem; border-radius: 8px;
       background: var(--well-bg); color: var(--well-ink); font-size: .8125rem;
       white-space: pre-wrap; user-select: text; }
.copy { border-radius: 8px; min-height: 2.375rem; }
.copy:disabled { color: var(--ink-3); background: var(--slate-soft); cursor: default; }

.filters { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin-block: 1rem; }
.chip { min-width: 2.5rem; font-family: var(--mono); }
.chip:where([data-filter="never-hit-qnx-only"]) { color: var(--fail); }
.chip:where([data-filter="newly-uncovered"], [data-filter="stale"]) { color: var(--warn); }
.chip:where([data-filter="covered-but-expected-zero"]) { color: var(--pass); }
.table-wrap { margin-top: .75rem; overflow: auto; border: 1px solid var(--border);
              border-radius: 8px; }
table { width: 100%; border-collapse: collapse; font-size: .875rem; }
caption { padding: .625rem .75rem; text-align: left; color: var(--ink-2); }
th, td { padding: .5rem .75rem; border-block-start: 1px solid var(--border);
         vertical-align: top; text-align: start; }
th { background: var(--slate-soft); color: var(--ink-2); font-weight: 600; }
td { font-variant-numeric: tabular-nums; }
td code { white-space: pre-wrap; }
td.qnx { background: var(--qnx-tint); color: var(--indigo); }
.symbol { font: 800 .9375rem/1.4 var(--mono); color: var(--warn); }
.never-hit-qnx-only { color: var(--fail); }
.covered-but-expected-zero { color: var(--pass); }
.blocked-note { display: flex; align-items: start; gap: .625rem; padding: .875rem 1rem;
                margin-top: .75rem; border: 1px dashed var(--border-strong);
                border-radius: 8px; background: var(--slate-soft); color: var(--ink-3); }
.blocked-note .icon { margin-top: .25rem; }
.blocked-note strong { color: var(--ink-2); }
.unchanged { margin-top: .75rem; padding: .5rem .875rem; border: 1px solid var(--border-strong);
             border-radius: 8px; }
.unchanged summary { min-height: 1.5rem; cursor: pointer; font-weight: 600; }
.empty { margin-top: .75rem; color: var(--ink-3); }
.foot { border-top: 1px solid var(--border); padding-block: 1rem 2rem; color: var(--ink-3);
        font-size: .8125rem; }
@media (max-width: 65rem) {
  .grid-2 { grid-template-columns: minmax(0, 1fr); }
  .kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 45rem) {
  .verdict { grid-template-columns: minmax(0, 1fr); padding: 1.125rem; }
  .v-side { align-items: flex-start; }
  .v-title { font-size: 1.5rem; }
}
@media (max-width: 35rem) {
  .kpis { grid-template-columns: minmax(0, 1fr); }
  .panel { padding: 1rem 1.125rem; }
}
@media (forced-colors: active) {
  .bar-cov, .bar-lock, .swatch { forced-color-adjust: none; background: Highlight; }
  .bar-lock, .swatch-lock { background: CanvasText; }
  .bar-total { outline: 1px solid CanvasText; }
  .swatch-uncovered { background: Canvas; border-color: CanvasText; }
}
"""

_THEME_INIT = """\
(function () {
  if (typeof document === 'undefined' || !document.documentElement) { return; }
  try {
    const saved = typeof localStorage === 'undefined' ? null : localStorage.getItem('cove-theme');
    if (saved === 'light' || saved === 'dark') { document.documentElement.dataset.theme = saved; }
  } catch (_) { /* Storage may be disabled for local files. */ }
}());
"""

_SCRIPT = """\
(function () {
  if (typeof document === 'undefined') { return; }
  if (typeof location !== 'undefined' &&
      new URLSearchParams(location.search).get('demo') === '1') {
    const banner = document.getElementById('demo-banner');
    if (banner) { banner.hidden = false; }
  }
  const status = document.getElementById('report-status');
  const root = document.documentElement;
  const theme = document.getElementById('theme');
  if (root && theme) {
    const system = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-color-scheme: dark)') : null;
    const icon = document.getElementById('cove-icon');
    const systemIcon = icon.getAttribute('href');
    const buttons = theme.querySelectorAll('button[data-theme-btn]');
    const syncTheme = () => {
      const override = root.dataset.theme;
      const active = override || (system && system.matches ? 'dark' : 'light');
      buttons.forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.themeBtn === active));
      });
      icon.setAttribute('href', override ? icon.dataset[override] : systemIcon);
    };
    buttons.forEach(button => {
      button.addEventListener('click', () => {
        root.dataset.theme = button.dataset.themeBtn;
        try {
          if (typeof localStorage !== 'undefined') {
            localStorage.setItem('cove-theme', root.dataset.theme);
          }
        } catch (_) { /* The current page still uses the selected theme. */ }
        syncTheme();
      });
    });
    if (system && typeof system.addEventListener === 'function') {
      system.addEventListener('change', syncTheme);
    }
    syncTheme();
    theme.hidden = false;
  }

  const filters = document.getElementById('drift-filters');
  if (filters) {
    const chips = filters.querySelectorAll('button[data-filter]');
    const rows = document.querySelectorAll('#drift-rows tr[data-class]');
    const empty = document.getElementById('no-filter-results');
    chips.forEach(chip => chip.addEventListener('click', () => {
      const selected = chip.dataset.filter;
      let shown = 0;
      chips.forEach(button => button.setAttribute('aria-pressed', String(button === chip)));
      rows.forEach(row => {
        row.hidden = selected !== 'all' && row.dataset.class !== selected;
        if (!row.hidden) { shown++; }
      });
      empty.hidden = shown > 0;
      status.textContent = shown + (shown === 1 ? ' drift item shown' : ' drift items shown');
    }));
    filters.hidden = false;
  }

  const plots = document.querySelectorAll('.bar-plot');
  plots.forEach(plot => {
    const reset = () => plot.classList.remove('tip-dismissed');
    plot.addEventListener('pointerenter', reset);
    plot.addEventListener('focus', reset);
  });
  if (typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        plots.forEach(plot => plot.classList.add('tip-dismissed'));
      }
    });
  }

  document.querySelectorAll('button[data-copy]').forEach(function (button) {
    button.addEventListener('click', async function () {
      const source = document.getElementById(button.dataset.copy);
      if (!source) { return; }
      const label = button.querySelector('span');
      try {
        await navigator.clipboard.writeText(source.textContent);
        label.textContent = 'Copied';
        status.textContent = 'Command copied.';
      } catch (_) {
        const range = document.createRange();
        const selection = window.getSelection();
        range.selectNodeContents(source);
        selection.removeAllRanges();
        selection.addRange(range);
        label.textContent = 'Copy manually';
        status.textContent = 'Command selected. Press Ctrl+C or Command+C to copy.';
      }
    });
    button.hidden = false;
  });
}());
"""


_BAY = "M7 6V16A9 9 0 0 0 25 16V6"
_TIDE = "M12 11H20M12 17H20"
_LOGO = f"""\
<svg class="logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
  <path class="logo-bay" d="{_BAY}"/>
  <path class="logo-tide" d="{_TIDE}"/>
</svg>
"""
_ICONS = """\
<svg width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false">
  <symbol id="i-check" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></symbol>
  <symbol id="i-x" viewBox="0 0 24 24"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></symbol>
  <symbol id="i-alert" viewBox="0 0 24 24"><path d="M8.6 3h6.8L21 8.6v6.8L15.4 21H8.6L3 15.4V8.6z M12 7.5v5.5M12 16.5v.01"/></symbol>
  <symbol id="i-warn" viewBox="0 0 24 24"><path d="M10.3 4.2L2.6 17.5a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0z M12 9.5v4M12 17v.01"/></symbol>
  <symbol id="i-lock" viewBox="0 0 24 24"><rect x="4.5" y="10.5" width="15" height="10" rx="2"/><path d="M8 10.5v-3a4 4 0 0 1 8 0v3"/></symbol>
  <symbol id="i-copy" viewBox="0 0 24 24"><rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5V6A1.5 1.5 0 0 0 14 4.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/></symbol>
  <symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/></symbol>
  <symbol id="i-moon" viewBox="0 0 24 24"><path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/></symbol>
</svg>
"""


def _icon(name: str) -> str:
    return (
        '<svg class="icon" aria-hidden="true" focusable="false">'
        f'<use href="#i-{_escaped(name)}"/></svg>'
    )


def _favicon(theme: str = "") -> str:
    light = ".tile{fill:#1D4ED8}.mark{stroke:#FFFFFF}"
    dark = ".tile{fill:#60A5FA}.mark{stroke:#0B1120}"
    colors = {
        "light": light,
        "dark": dark,
        "": light + "@media (prefers-color-scheme: dark){" + dark + "}",
    }[theme]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        f"<style>{colors}</style>"
        '<rect class="tile" width="32" height="32" rx="8"/>'
        '<g class="mark" fill="none" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="{_BAY}" stroke-width="3.5"/><path d="{_TIDE}" stroke-width="3"/>'
        "</g></svg>"
    )
    return "data:image/svg+xml," + quote(svg, safe="")


def _command_block(
    title: str,
    element_id: str,
    command: str,
    hint: str,
    *,
    disabled: bool = False,
) -> str:
    element_id = _escaped(element_id)
    disabled_attr = " disabled" if disabled else ""
    return (
        f'<div class="action"><h3 id="{element_id}-title">{_escaped(title)}</h3>\n'
        f"<p>{_escaped(hint)}</p>"
        f'<div class="action-command"><code id="{element_id}" class="cmd">'
        f"{_escaped(command)}</code>\n"
        f'<button class="copy" type="button" data-copy="{element_id}" '
        f'aria-labelledby="{element_id}-copy {element_id}-title" hidden{disabled_attr}>'
        f'{_icon("copy")}<span id="{element_id}-copy">Copy</span></button></div></div>'
    )


def _drift_table(result: PlanResult) -> str:
    rows = "".join(
        f'<tr data-class="{_escaped(drift.drift_class)}">'
        f'<td class="symbol {_escaped(drift.drift_class)}">{_SYMBOL[drift.drift_class]}</td>'
        f"<td><code>{_escaped(drift.file)}:{_escaped(drift.line)}</code></td>"
        f'<td class="{"qnx" if drift.qnx_only else ""}">{"yes" if drift.qnx_only else "no"}</td>'
        f"<td>{_escaped('n/a' if drift.expected is None else drift.expected)}</td>"
        f"<td>{_escaped('n/a' if drift.observed is None else drift.observed)}</td>"
        f"<td><code>{_escaped(drift.source_text)}</code></td>"
        "</tr>"
        for drift in result.drifts
    )
    return (
        "<table>\n<caption>Four drift classes: newly-uncovered (-), "
        "covered-but-expected-zero (+), stale (~), never-hit-qnx-only (!)</caption>\n"
        "<thead><tr><th scope=\"col\">Class</th><th scope=\"col\">Line</th>"
        "<th scope=\"col\">QNX-only</th><th scope=\"col\">Expected</th>"
        "<th scope=\"col\">Observed</th><th scope=\"col\">Source</th></tr></thead>\n"
        f'<tbody id="drift-rows">{rows}</tbody>\n</table>'
    )


def _divergence_table(divergences: tuple[DivergenceItem, ...]) -> str:
    rows = "".join(
        "<tr>"
        f"<td><code>{_escaped(item.file)}:{_escaped(item.line)}</code></td>"
        f"<td>run 1: {_escaped(_hits(item.run1))}</td>"
        f"<td>run 2: {_escaped(_hits(item.run2))}</td>"
        "</tr>"
        for item in divergences
    )
    return (
        "<table>\n<caption>Dual-harvest divergence</caption>\n"
        "<thead><tr><th scope=\"col\">Line</th><th scope=\"col\">Run 1</th>"
        "<th scope=\"col\">Run 2</th></tr></thead>\n"
        f"<tbody>{rows}</tbody>\n</table>"
    )


def _verdict(result: PlanResult, confirmation: str) -> str:
    coverage = _coverage(result)
    tone, icon, headline, lead = {
        "DRIFT": ("fail", "alert", coverage,
                  "Review each change before accepting a new baseline."),
        "UNSTABLE": ("solid", "x", "Dual-harvest mismatch",
                     "Cove withholds coverage and drift until the two harvests agree."),
        "PASS": ("pass", "check", "Coverage matches the lockfile",
                 "Both harvests agree. Cove found 0 drift lines."),
    }[result.verdict]
    unstable = result.verdict == "UNSTABLE"
    if unstable:
        summary = f"{len(result.divergences)} divergent lines · Drift diff blocked"
    else:
        summary = f"{coverage} · {len(result.drifts)} drift items"
    jump = '<a class="v-jump" href="#divergences">Jump to divergent lines</a>' if unstable else ""
    return f"""\
<section class="verdict" data-tone="{_escaped(tone)}" aria-labelledby="verdict-title">
  <div>
    <h1 class="v-title" id="verdict-title"><span class="v-badge">{_icon(icon)}[{_escaped(result.verdict)}]</span> {_escaped(headline)}</h1>
    <p class="v-lead">{_escaped(lead)}</p>
    <p class="v-cli">CLI summary <code>{_escaped(summary)}</code></p>
  </div>
  <div class="v-side">
    <p class="pill-label">Dual-harvest check</p>
    <p class="pill">{_icon("x" if unstable else "check")}{_escaped(confirmation)}</p>
    <p class="exit">Exit {_escaped(result.exit_code)}</p>
    {jump}
  </div>
</section>"""


def _kpis(
    result: PlanResult, lock_path: str, confirmation: str, counts: Counter[str],
) -> str:
    harvests = (
        f"Run 1: {_hits(result.run1_total_hits)} · Run 2: {_hits(result.run2_total_hits)}"
    )
    breakdown = " · ".join(
        f"{_SYMBOL[name]} {counts[name]}" for name in _FILTER_LABELS
    )
    unstable = result.verdict == "UNSTABLE"
    qnx_count = f"{result.qnx_only_hit}/{result.qnx_only_total} lines"
    qnx_detail = (
        f"{_coverage(result).removeprefix('QNX-only coverage: ')} "
        f"· lock {result.qnx_only_lock_hit}/{result.qnx_only_total}"
    )
    drift_value = "Blocked" if unstable else len(result.drifts)
    qnx_value = "Withheld" if unstable else qnx_count
    qnx_meta = "Coverage requires matching runs." if unstable else qnx_detail
    drift_meta = "Harvests must agree first." if unstable else breakdown
    return f"""\
<section aria-labelledby="kpi-heading">
  <h2 class="sr-only" id="kpi-heading">Key metrics</h2>
  <ul class="kpis">
    <li class="kpi">
      <h3>QNX-Only Hit</h3>
      <p class="kpi-value">{_escaped(qnx_value)}</p>
      <p class="kpi-meta">{_escaped(qnx_meta)}</p>
    </li>
    <li class="kpi">
      <h3>Drift Items</h3>
      <p class="kpi-value">{_escaped(drift_value)}</p>
      <p class="kpi-meta mono">{_escaped(drift_meta)}</p>
    </li>
    <li class="kpi">
      <h3>Dual-Harvest Status</h3>
      <p class="kpi-value mono">{_escaped(confirmation)}</p>
      <p class="kpi-meta">{_escaped(harvests)}</p>
    </li>
    <li class="kpi">
      <h3>Lockfile Baseline</h3>
      <p class="kpi-value mono">{_escaped(lock_path)}</p>
      <p class="kpi-meta">SHA-256 <code>{_escaped(result.lock_sha256 or "not recorded")}</code></p>
    </li>
  </ul>
</section>"""


def _coverage_chart(result: PlanResult) -> str:
    if not result.files or result.verdict == "UNSTABLE":
        return '<p class="empty">No file coverage to chart.</p>'

    # Reverse recorded coverage changes among the current executable lines.
    # PlanResult has no per-file lock totals for untracked lines.
    adjustments: Counter[str] = Counter()
    for drift in result.drifts:
        if drift.expected is not None and drift.observed is not None:
            adjustments[drift.file] += (drift.expected > 0) - (drift.observed > 0)

    maximum = max(summary.total_lines for summary in result.files)

    def percent(lines: int) -> str:
        return _escaped(f"{100 * lines / (maximum or 1):.8g}%")

    step = max(1, (maximum + 3) // 4)
    ticks = "".join(
        f'<span class="axis-tick" style="left:{percent(tick)}">{_escaped(tick)}</span>'
        for tick in (*range(0, maximum, step), maximum)
    )
    rows = []
    for index, summary in enumerate(result.files):
        covered, total = summary.covered_lines, summary.total_lines
        baseline = min(total, max(0, covered + adjustments[summary.file]))
        file = _escaped(summary.file)
        tip = _escaped(f"{covered} of {total} lines covered · Estimated lock baseline: {baseline}")
        fraction = _escaped(f"{covered / total:.1%}" if total else "n/a")
        tip_id = _escaped(f"bar-tip-{index}")
        rows.append(f"""\
    <li class="bar-row">
      <code class="bar-label" aria-hidden="true">{file}</code>
      <div class="bar-plot" tabindex="0" role="img" aria-label="{file}" aria-describedby="{tip_id}">
        <span class="bar-total" style="width:{percent(total)}"></span>
        <span class="bar-cov" style="width:{percent(covered)}"></span>
        <span class="bar-lock" style="left:{percent(baseline)}"></span>
        <span id="{tip_id}" class="tip" role="tooltip">{tip}</span>
      </div>
      <span class="bar-value">{_escaped(covered)} / {_escaped(total)} lines · {fraction}</span>
    </li>""")
    return f"""\
<p class="panel-sub">Covered and total executable lines share one scale from zero.
  The tick estimates the lockfile baseline from recorded drift on current executable lines.</p>
<ul class="legend">
  <li><span class="swatch"></span>Covered</li>
  <li><span class="swatch swatch-uncovered"></span>Uncovered</li>
  <li><span class="swatch swatch-lock"></span>Lockfile baseline estimate</li>
</ul>
<div class="coverage-chart">
  <ul class="bars" aria-label="Executable line coverage by file">{"".join(rows)}</ul>
  <div class="axis" aria-hidden="true">
    <span></span><div class="axis-scale">{ticks}</div><span>Executable lines</span>
  </div>
</div>"""


def _drift_filters(counts: Counter[str]) -> str:
    chips = "".join(
        f'<button class="chip" type="button" data-filter="{_escaped(name)}" '
        f'aria-pressed="false" aria-controls="drift-rows">'
        f"{_escaped(f'{label} ({_SYMBOL[name]}) ({counts[name]})')}</button>"
        for name, label in _FILTER_LABELS.items()
    )
    return (
        '<div class="filters" id="drift-filters" role="group" '
        'aria-label="Filter drift by class" hidden>'
        '<button class="chip" type="button" data-filter="all" aria-pressed="true" '
        f'aria-controls="drift-rows">All ({_escaped(counts.total())})</button>{chips}</div>'
    )


def render_html(
    result: PlanResult,
    lock_path: str | None = None,
    live: dict[str, object] | None = None,
) -> str:
    """One self-contained HTML5 report; every dynamic value is HTML-escaped.

    ``lock_path`` is the ``--lock`` the caller actually selected; it is
    shell-quoted before escaping so the copyable commands replay verbatim.
    ``live`` carries the effective live options (``ifs``, ``transport``,
    ``timeout``, ``debug_serial``) so a copyable command replays the same run.
    """
    unstable = result.verdict == "UNSTABLE"
    confirmation = "Run 1 ≠ Run 2" if unstable else "Run 1 = Run 2"
    counts = Counter(drift.drift_class for drift in result.drifts)
    demo_attr = "" if result.demo_mode else " hidden"
    if lock_path is None:
        lock_path = "fixtures/coverage.lock" if result.demo_mode else "coverage.lock"
    plan_fields = ["--demo"] if result.demo_mode else []
    if not result.demo_mode and live:
        if live.get("ifs") is not None:
            plan_fields.append(f"--ifs={live['ifs']}")
        if live.get("transport") is not None:
            plan_fields.append(f"--transport={live['transport']}")
        if live.get("timeout") is not None:
            plan_fields.append(f"--timeout={live['timeout']}")
        if live.get("debug_serial"):
            plan_fields.append("--debug-serial")
    # "=" keeps a path like "-baseline.lock" a value, not a flag, after copying.
    apply_command = shlex.join(["cove", "apply", *plan_fields, f"--lock={lock_path}"])
    undo_command = shlex.join(["cove", "undo", f"--lock={lock_path}"])
    # The CLI already shell-quotes the original argv, including its invocation.
    repro = result.repro_command or "(no reproduction command recorded)"
    apply_hint = {
        "DRIFT": "Saves a backup, then writes the new lockfile.",
        "UNSTABLE": "Available once both harvests match.",
        "PASS": "The current harvest already matches the baseline.",
    }[result.verdict]
    blocks = [
        _command_block(
            "Reproduce this plan",
            "cmd-repro",
            repro,
            "Replay the report with the original options.",
        ),
        _command_block(
            "Accept this harvest as the baseline",
            "cmd-apply",
            apply_command,
            apply_hint,
            disabled=result.verdict != "DRIFT",
        ),
        _command_block(
            "Restore the previous baseline",
            "cmd-undo",
            undo_command,
            "Restores the lockfile from its .bak file.",
        ),
    ]
    files = "".join(
        _command_block(
            f"Plan only {summary.file}",
            f"cmd-file-{index}",
            shlex.join(
                ["cove", "plan", *plan_fields, f"--lock={lock_path}", f"--file={summary.file}"]
            ),
            "Narrows the drift diff to this file.",
        )
        for index, summary in enumerate(result.files)
    )
    divergence = ""
    if unstable:
        divergence = f"""\
<section class="panel panel-alert" aria-labelledby="divergences">
  <h2 id="divergences">Divergent lines</h2>
  <p class="panel-sub">Compare hit counts from Run 1 and Run 2.</p>
  <div class="table-wrap" tabindex="0" role="region" aria-label="Dual-harvest divergence">
    {_divergence_table(result.divergences)}
  </div>
</section>"""
        drift_body = (
            f'<div class="blocked-note">{_icon("lock")}'
            "<p><strong>Drift diff blocked.</strong> Cove can classify drift "
            "once both harvests match line by line.</p></div>"
        )
    elif result.verdict == "DRIFT" and result.drifts:
        drift_body = f"""\
{_drift_filters(counts)}
<div class="table-wrap" tabindex="0" role="region" aria-label="Drift lines">
  {_drift_table(result)}
</div>
<p class="empty" id="no-filter-results" hidden>No drift items in this class.</p>"""
    else:
        drift_body = '<p class="empty">0 drift lines vs coverage.lock.</p>'
    if files and not unstable:
        count = len(result.files)
        if result.verdict == "PASS":
            label = f"{count} unchanged file" + ("s" if count != 1 else "")
        else:
            label = "Per-file commands"
        drift_body += (
            f'<details class="unchanged"><summary>{_escaped(label)}</summary>{files}</details>'
        )
    elif files:
        blocks.append(files)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<script id="theme-init">
{_THEME_INIT}</script>
<link rel="icon" type="image/svg+xml" id="cove-icon" href="{_escaped(_favicon())}" data-light="{_escaped(_favicon("light"))}" data-dark="{_escaped(_favicon("dark"))}">
<title>Cove coverage plan: {_escaped(result.verdict)}</title>
<style>
{_STYLE}</style>
</head>
<body>
<a class="skip" href="#main">Skip to report</a>
{_ICONS}<div id="demo-banner" class="demo-banner" role="status"{demo_attr}>
  <div class="wrap demo-inner">
    <p class="demo-title">{_icon("warn")}DEMO MODE: CACHED QNX 8.0 FIXTURE</p>
    <p>This report replays recorded harvests from <code>fixtures/</code>. No QEMU boot ran.</p>
  </div>
</div>
<header class="topbar">
  <div class="wrap topbar-inner">
    <div class="brand">
      <p class="lockup">{_LOGO}<span class="brand-name">Cove</span></p>
      <p class="brand-sub">Coverage drift report<br>Locked QNX coverage plans</p>
    </div>
    <div class="theme" id="theme" role="group" aria-label="Color theme" hidden>
      <button type="button" data-theme-btn="light" aria-pressed="false">{_icon("sun")}Light</button>
      <button type="button" data-theme-btn="dark" aria-pressed="false">{_icon("moon")}Dark</button>
    </div>
  </div>
  <div class="wrap">
    <dl class="meta" aria-label="Run details">
      <div><dt>Lockfile</dt><dd><code>{_escaped(lock_path)}</code></dd></div>
      <div><dt>Harvests</dt><dd>{_escaped("Cached fixture replay" if result.demo_mode else "Dual harvest")}</dd></div>
    </dl>
  </div>
</header>
<main class="wrap" id="main" tabindex="-1">
  {_verdict(result, confirmation)}
  {_kpis(result, lock_path, confirmation, counts)}
  {divergence}
  <div class="grid-2">
    <section class="panel" aria-labelledby="coverage">
      <h2 id="coverage">Line coverage by file</h2>
      {_coverage_chart(result)}
    </section>
    <section class="panel" aria-labelledby="commands">
      <h2 id="commands">Next commands</h2>
      <p class="panel-sub">Run from the repository root.</p>
      {"".join(blocks)}
    </section>
  </div>
  <section class="panel" aria-labelledby="drift">
    <h2 id="drift">Drift</h2>
    {drift_body}
  </section>
</main>
<footer class="foot"><p class="wrap">Cove · Coverage plan rendered for offline review.</p></footer>
<div class="sr-only" id="report-status" role="status"></div>
<script>
{_SCRIPT}</script>
</body>
</html>
"""
