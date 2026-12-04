"""Terraform-style CLI plan and the zero-dependency, escaped HTML report."""

from __future__ import annotations

import html
import shlex

from cove.models import DivergenceItem, DriftItem, PlanResult

_SYMBOL = {
    "newly-uncovered": "-",
    "covered-but-expected-zero": "+",
    "stale": "~",
    "never-hit-qnx-only": "!",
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
:root { color-scheme: light; }
body { margin: 0; font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
       background: #f8fafc; color: #0f172a; }
header, main, footer { max-width: 60rem; margin: 0 auto; padding: 0 1.25rem; }
header { padding-top: 1.5rem; }
h1 { font-size: 1.5rem; margin: .25rem 0; }
h2 { font-size: 1.1rem; margin: 1.75rem 0 .5rem; }
.brand { margin: 0; font-weight: 700; color: #1d4ed8; letter-spacing: .02em; }
.verdict { padding: .1em .4em; border-radius: .25rem; font-weight: 700; }
.verdict-pass { background: #f0fdf4; color: #15803d; }
.verdict-drift, .verdict-unstable { background: #fef2f2; color: #b91c1c; }
.summary, .harvest { margin: .25rem 0; color: #334155; }
.demo-banner { background: #854d0e; color: #fefce8; padding: .6rem 1.25rem; font-weight: 700; }
main section { background: #fff; border: 1px solid #cbd5e1; border-radius: .5rem;
               padding: .75rem 1rem; margin: 1rem 0; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: .25rem 1rem; margin: 0; }
dt { color: #475569; }
dd { margin: 0; font-variant-numeric: tabular-nums; }
table { width: 100%; border-collapse: collapse; font-size: .9rem; }
th, td { text-align: left; padding: .35rem .5rem; border-bottom: 1px solid #e2e8f0;
         vertical-align: top; }
th { color: #475569; font-weight: 600; }
code, .cmd { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .875rem; }
.cmd { display: block; background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: .25rem;
       padding: .4rem .6rem; overflow-x: auto; white-space: pre; }
button { font: inherit; padding: .2rem .6rem; border: 1px solid #1d4ed8; border-radius: .25rem;
         background: #fff; color: #1d4ed8; cursor: pointer; }
button:hover { background: #eff6ff; }
.symbol { font-weight: 700; font-family: ui-monospace, Menlo, monospace; }
.skip { position: absolute; left: -999px; }
.skip:focus { position: static; }
footer { color: #475569; font-size: .85rem; padding-bottom: 2rem; }
"""

_SCRIPT = """\
(function () {
  var params = new URLSearchParams(location.search);
  if (params.get('demo') === '1') {
    var banner = document.getElementById('demo-banner');
    if (banner) { banner.hidden = false; }
  }
  document.querySelectorAll('button[data-copy]').forEach(function (button) {
    button.addEventListener('click', function () {
      var source = document.getElementById(button.dataset.copy);
      if (!source) { return; }
      navigator.clipboard.writeText(source.textContent).then(function () {
        button.textContent = 'Copied';
      });
    });
  });
}());
"""


def _command_block(title: str, element_id: str, command: str, hint: str) -> str:
    return (
        f"<h3>{_escaped(title)}</h3>\n"
        f'<code id="{element_id}" class="cmd">{_escaped(command)}</code>\n'
        f'<p><button type="button" data-copy="{element_id}">Copy</button>'
        f" {_escaped(hint)}</p>"
    )


def _drift_table(result: PlanResult) -> str:
    rows = "".join(
        "<tr>"
        f'<td class="symbol {_escaped(drift.drift_class)}">{_SYMBOL[drift.drift_class]}</td>'
        f"<td><code>{_escaped(drift.file)}:{drift.line}</code></td>"
        f"<td>{'yes' if drift.qnx_only else 'no'}</td>"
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
        f"<tbody>{rows}</tbody>\n</table>"
    )


def _divergence_table(divergences: tuple[DivergenceItem, ...]) -> str:
    rows = "".join(
        "<tr>"
        f"<td><code>{_escaped(item.file)}:{item.line}</code></td>"
        f"<td>run 1: {_hits(item.run1)}</td>"
        f"<td>run 2: {_hits(item.run2)}</td>"
        "</tr>"
        for item in divergences
    )
    return (
        "<table>\n<caption>Dual-harvest divergence</caption>\n"
        "<thead><tr><th scope=\"col\">Line</th><th scope=\"col\">Run 1</th>"
        "<th scope=\"col\">Run 2</th></tr></thead>\n"
        f"<tbody>{rows}</tbody>\n</table>"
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
    verdict_class = f"verdict-{result.verdict.lower()}"
    lock = result.lock_sha256 or "not recorded"
    demo_attr = "" if result.demo_mode else " hidden"
    banner = (
        f'<div id="demo-banner" class="demo-banner" role="status"{demo_attr}>'
        "DEMO MODE: CACHED QNX 8.0 FIXTURE — this report replays checked-in "
        "harvests; no QNX 8.0 target ran.</div>"
    )

    if result.verdict == "UNSTABLE":
        harvest_state = (
            f"Run 1: {result.run1_total_hits} hits != Run 2: {result.run2_total_hits} hits"
        )
        divergence_section = (
            '<section aria-labelledby="divergences">\n'
            '  <h2 id="divergences">Divergences</h2>\n'
            f"  {_divergence_table(result.divergences)}\n</section>\n"
        )
        drift_body = (
            "<p>Drift diff blocked: the two harvests disagree, so no line is trusted "
            "as a baseline.</p>"
        )
    else:
        harvest_state = (
            f"Run 1: {result.run1_total_hits} hits == Run 2: {result.run2_total_hits} hits"
        )
        divergence_section = ""
        drift_body = (
            _drift_table(result)
            if result.drifts
            else "<p>0 drift lines vs coverage.lock.</p>"
        )

    if lock_path is None:
        lock_path = "fixtures/coverage.lock" if result.demo_mode else "coverage.lock"
    mode = ["--demo"] if result.demo_mode else []
    # Every generated command must replay the run that produced this report.
    plan_fields: list[str] = list(mode)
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
    repro = result.repro_command or "(no reproduction command recorded)"
    blocks = [
        _command_block(
            "Reproduce this plan",
            "cmd-repro",
            repro,
            "Run this from the repository root.",
        ),
        _command_block(
            "Accept this harvest as the baseline",
            "cmd-apply",
            apply_command,
            "Writes coverage.lock.bak first.",
        ),
        _command_block(
            "Restore the previous baseline",
            "cmd-undo",
            undo_command,
            "Copies coverage.lock.bak back.",
        ),
    ]
    for index, summary in enumerate(result.files):
        blocks.append(
            _command_block(
                f"Plan only {summary.file}",
                f"cmd-file-{index}",
                shlex.join(
                    [
                        "cove",
                        "plan",
                        *plan_fields,
                        f"--lock={lock_path}",
                        f"--file={summary.file}",
                    ]
                ),
                "Narrows the drift diff to this file.",
            )
        )
    commands = "\n  ".join(blocks)
    summary = _escaped(
        f"{_coverage(result)} · {len(result.drifts)} drift items · Exit {result.exit_code}"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cove coverage plan: {_escaped(result.verdict)}</title>
<style>
{_STYLE}</style>
</head>
<body>
{banner}
<header>
  <p class="brand">Cove</p>
  <h1><span class="verdict {verdict_class}">[{_escaped(result.verdict)}]</span> coverage plan</h1>
  <p class="summary">{summary}</p>
  <p class="harvest">{_escaped(harvest_state)}</p>
</header>
<main id="main">
<section aria-labelledby="kpis">
  <h2 id="kpis">Summary</h2>
  <dl>
    <dt>QNX-only hit</dt><dd>{result.qnx_only_hit}/{result.qnx_only_total} lines</dd>
    <dt>QNX-only vs lock</dt><dd>{result.qnx_only_lock_hit}/{result.qnx_only_total} lines</dd>
    <dt>Dual harvest</dt><dd>{_escaped(harvest_state)}</dd>
    <dt>Drift items</dt><dd>{len(result.drifts)}</dd>
    <dt>Lockfile SHA-256</dt><dd>{_escaped(lock)}</dd>
  </dl>
</section>
<section aria-labelledby="commands">
  <h2 id="commands">Copyable commands</h2>
  {commands}
</section>
{divergence_section}<section aria-labelledby="drift">
  <h2 id="drift">Drift</h2>
  {drift_body}
</section>
</main>
<footer>Generated by Cove from one PlanResult. No external assets; safe offline.</footer>
<script>
{_SCRIPT}</script>
</body>
</html>
"""
