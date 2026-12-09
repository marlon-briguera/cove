"""Behaviour tests for the Terraform-style CLI plan and the escaped HTML report."""

import hashlib
import html
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote

import pytest

from cove.__main__ import _parser
from cove.demo import load_demo_harvests
from cove.models import (
    DivergenceItem,
    DriftItem,
    FileSummary,
    PlanResult,
    load_lockfile,
)
from cove.planner import reconcile
from cove.render import render_cli, render_html

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"

DRIFT_SYMBOLS = {
    "newly-uncovered": "-",
    "covered-but-expected-zero": "+",
    "stale": "~",
    "never-hit-qnx-only": "!",
}


def _drift_result() -> PlanResult:
    run1, run2 = load_demo_harvests(FIXTURES)
    lock = load_lockfile(FIXTURES / "coverage.lock")
    return reconcile(
        run1,
        run2,
        lock,
        ROOT,
        demo_mode=True,
        repro_command=(
            "python3 -m cove plan --demo --lock fixtures/coverage.lock "
            "--html out/report.html"
        ),
    )


def _unstable_result() -> PlanResult:
    run1, run2 = load_demo_harvests(FIXTURES, unstable=True)
    lock = load_lockfile(FIXTURES / "coverage.lock")
    return reconcile(run1, run2, lock, ROOT, demo_mode=True)


def _pass_result() -> PlanResult:
    return PlanResult(
        verdict="PASS",
        exit_code=0,
        demo_mode=False,
        run1_total_hits=2,
        run2_total_hits=2,
        qnx_only_hit=0,
        qnx_only_total=0,
        qnx_only_lock_hit=0,
        divergences=(),
        drifts=(),
        files=(),
        repro_command="",
    )


# --- CLI plan ----------------------------------------------------------------


def test_cli_plan_shows_verdict_dual_harvest_and_exit_code() -> None:
    text = render_cli(_drift_result())

    assert "[DRIFT]" in text
    assert "[run 1/2] 21 hits" in text
    assert "[run 2/2] 21 hits" in text
    assert "QNX-only coverage:" in text
    assert "Exit 1" in text


def test_cli_plan_uses_one_terraform_symbol_per_drift_class() -> None:
    result = _drift_result()

    text = render_cli(result)

    for drift in result.drifts:
        symbol = DRIFT_SYMBOLS[drift.drift_class]
        assert f" {symbol} {drift.file}:{drift.line}" in text
    # The QNX-only miss must be pushed by `!` and never double-counted as `-`.
    assert " - fixtures/hal_qnx.c:57" not in text


def test_cli_plan_reports_qnx_only_coverage_delta_against_lock() -> None:
    text = render_cli(_drift_result())

    # 2 of 3 QNX-only lines hit now; the lock expected 1 of 3.
    assert "QNX-only coverage: 66.7% (+33.3 pp vs lock)" in text


def test_cli_plan_says_not_applicable_without_qnx_only_lines() -> None:
    text = render_cli(_pass_result())

    assert "QNX-only coverage: n/a" in text


def test_cli_plan_names_the_html_report_only_when_written() -> None:
    result = _drift_result()

    without = render_cli(result)
    with_report = render_cli(result, report_path="out/report.html")

    assert "HTML report:" not in without
    assert "HTML report: out/report.html" in with_report


def test_cli_plan_discloses_demo_mode_with_the_repro_command() -> None:
    text = render_cli(_drift_result())

    assert "DEMO MODE: CACHED QNX 8.0 FIXTURE" in text
    assert (
        "python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html"
        in text
    )


def test_cli_pass_state_is_clean_and_exit_zero() -> None:
    text = render_cli(_pass_result())

    assert "[PASS]" in text
    assert "Exit 0" in text
    assert " - fixtures/hal_qnx.c" not in text
    assert "DEMO MODE" not in text


def test_cli_unstable_blocks_the_diff_and_lists_every_divergence() -> None:
    result = _unstable_result()

    text = render_cli(result)

    assert "[UNSTABLE]" in text
    assert "[run 1/2] 21 hits" in text
    assert "[run 2/2] 24 hits" in text
    assert "! fixtures/hal_qnx.c:42" in text and "run1=1, run2=2" in text
    assert "! fixtures/hal_qnx.c:57" in text and "run1=0, run2=1" in text
    # No drift classes are rendered while the dual harvest is untrusted.
    assert " - fixtures/hal_qnx.c" not in text
    assert "Exit 1" in text


# --- HTML report -------------------------------------------------------------


def test_html_report_is_self_contained_and_zero_dependency() -> None:
    text = render_html(_drift_result())

    assert text.startswith("<!DOCTYPE html>")
    links = re.findall(r"<link\b[^>]*>", text, re.IGNORECASE)
    assert len(links) == 1
    assert 'rel="icon"' in links[0]
    icon_urls = re.findall(r'(?:href|data-light|data-dark)="([^"]+)"', links[0])
    assert len(icon_urls) == 3
    for icon_url in icon_urls:
        prefix, _, encoded = icon_url.partition(",")
        assert prefix == "data:image/svg+xml"
        svg = unquote(encoded)
        assert svg.startswith("<svg ")
        assert svg.count('xmlns="http://www.w3.org/2000/svg"') == 1
        assert not re.search(
            r"https?://|@import|(?:src|href)\s*=", svg.replace(
                'xmlns="http://www.w3.org/2000/svg"', "", 1
            ), re.IGNORECASE,
        )

    assert re.search(r"<script\b[^>]*\bsrc\s*=", text, re.IGNORECASE) is None
    assert re.search(r"https?://|@import", text, re.IGNORECASE) is None
    assert re.search(r"""(?:src|href)\s*=\s*['"]//""", text, re.IGNORECASE) is None


def test_html_theme_controls_and_cove_mark_match_the_offline_favicon() -> None:
    text = render_html(_drift_result())

    assert "light-dark(#F8FAFC, #0B1120)" in text
    assert ':root[data-theme="light"]' in text
    assert ':root[data-theme="dark"]' in text
    assert "(prefers-color-scheme: dark)" in text
    for theme in ("light", "dark"):
        assert re.search(rf'data-theme-btn="{theme}" aria-pressed="(?:true|false)"', text)
    assert 'aria-label="Color theme"' in text
    assert '--logo-tide:' in text
    assert '<svg class="logo" viewBox="0 0 32 32" aria-hidden="true"' in text
    assert re.search(r"<svg\b[^>]*\bxmlns=", text) is None
    assert '<span class="brand-name">Cove</span>' in text
    favicon = re.search(r'<link\b[^>]*href="data:image/svg\+xml,([^"]+)"', text)
    assert favicon is not None
    svg = unquote(favicon.group(1))
    assert "(prefers-color-scheme: dark)" in svg
    for path in ("M7 6V16A9 9 0 0 0 25 16V6", "M12 11H20M12 17H20"):
        assert f'd="{path}"' in text and f'd="{path}"' in svg


def test_html_stored_theme_is_applied_before_styles_when_available() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to execute the embedded report script")

    text = render_html(_pass_result())
    script = re.search(r'<script id="theme-init">\n(.*?)</script>', text, re.DOTALL)
    assert script is not None and script.end() < text.index("<style>")
    harness = (
        "const init = new Function(" + json.dumps(script.group(1)) + ");\n"
        "function run(saved) {\n"
        "  globalThis.document = { documentElement: { dataset: {} } };\n"
        "  globalThis.localStorage = { getItem(key) {\n"
        "    if (saved === 'denied') { throw Error('storage denied'); }\n"
        "    return key === 'cove-theme' ? saved : null;\n"
        "  } };\n"
        "  init();\n"
        "  return document.documentElement.dataset.theme || null;\n"
        "}\n"
        "process.stdout.write(JSON.stringify("
        "['light', 'dark', 'denied', 'system', null].map(run)));\n"
    )
    completed = subprocess.run([node, "-e", harness], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == ["light", "dark", None, None, None]


@pytest.mark.parametrize(
    ("build_result", "verdict", "confirmation", "drift_value"),
    [
        (_drift_result, "DRIFT", "Run 1 = Run 2", "4"),
        (_unstable_result, "UNSTABLE", "Run 1 ≠ Run 2", "Blocked"),
        (_pass_result, "PASS", "Run 1 = Run 2", "0"),
    ],
)
def test_html_uses_the_actual_verdict_harvest_and_four_kpis(
    build_result, verdict: str, confirmation: str, drift_value: str
) -> None:
    digest = "f3" * 32
    text = render_html(replace(build_result(), lock_sha256=digest))

    assert f"[{verdict}]" in text
    assert "data-state-btn" not in text and "Mockup preview" not in text
    assert confirmation in text
    cards = re.findall(r'<li class="kpi">(.*?)</li>', text, re.DOTALL)
    assert len(cards) == 4
    labels = ("QNX-Only Hit", "Drift Items", "Dual-Harvest Status", "Lockfile Baseline")
    verdict_icon = {"DRIFT": "alert", "UNSTABLE": "x", "PASS": "check"}[verdict]
    harvest_badge = ("[UNSTABLE]", "x") if verdict == "UNSTABLE" else ("[PASS]", "check")
    badges = (
        (f"[{verdict}]", verdict_icon), (f"[{verdict}]", verdict_icon),
        harvest_badge, ("BASELINE", "lock"),
    )
    for card, label, (badge, icon) in zip(cards, labels, badges, strict=True):
        assert f"<h3>{label}</h3>" in card
        assert re.search(
            rf'<span class="badge"[^>]*><svg\b[^>]*><use href="#i-{icon}"/></svg>'
            rf'{re.escape(badge)}</span>',
            card,
        )
    assert f">{drift_value}<" in cards[1]
    assert confirmation in cards[2]
    assert digest in cards[3]
    if verdict == "DRIFT":
        assert "66.7%" in cards[0] and "+33.3 pp" in cards[0]
        assert "+1 vs lock" in cards[0]
        for drift_class in ("Newly Uncovered", "Covered-But-Expected-Zero", "Stale",
                            "Never-Hit QNX-Only"):
            assert drift_class in cards[1]
        title = text.split('id="verdict-title">', 1)[1].split("</h1>", 1)[0]
        assert "QNX-only coverage" in title
        assert "66.7%" in title and "+33.3 pp" in title


def test_html_chart_uses_one_zero_based_scale_and_plan_files_only(tmp_path: Path) -> None:
    result = replace(
        _drift_result(),
        files=(
            FileSummary("src/reader.c", 12, 20, 0, 0, 2),
            FileSummary("src/writer.c", 0, 10, 0, 0, 0),
        ),
        drifts=(
            DriftItem("newly-uncovered", "src/reader.c", 3, 1, 0, False, ""),
            DriftItem("stale", "src/reader.c", 23, 9, None, False, ""),
        ),
    )
    text = render_html(result, lock_path=str(tmp_path / "missing.lock"))
    chart = text.split('<h2 id="coverage">')[1].split("</section>", 1)[0]

    assert re.search(r'class="axis-tick" style="left:0%">0</span>', chart)
    assert re.search(r'class="axis-tick" style="left:100%">20</span>', chart)
    assert chart.count('class="bar-row"') == len(result.files)
    for index, file, total_width, covered_width in (
        (0, "src/reader.c", "100%", "60%"),
        (1, "src/writer.c", "50%", "0%"),
    ):
        row = chart.split('class="bar-row"')[index + 1].split("</li>", 1)[0]
        assert file in row
        assert f'class="bar-total" style="width:{total_width}"' in row
        assert f'class="bar-cov" style="width:{covered_width}"' in row
        assert 'class="bar-lock"' not in row
        assert f'tabindex="0" role="img" aria-label="{file}"' in row
        assert f'aria-describedby="bar-tip-{index}"' in row
        assert f'id="bar-tip-{index}" class="tip" role="tooltip"' in row
        assert "Lockfile baseline unavailable" in row
    assert 'class="swatch swatch-lock"' not in chart
    assert "fixtures/hal_qnx.c" not in chart


@pytest.mark.parametrize(("total", "marker", "axis_max"), [(25, "76%", 25), (17, "100%", 19)])
def test_html_chart_uses_the_selected_lock_even_when_its_count_exceeds_current_lines(
    total: int, marker: str, axis_max: int,
) -> None:
    result = _drift_result()
    result = replace(result, files=(
        replace(result.files[0], covered_lines=16, total_lines=total),
        FileSummary("src/untracked.c", 1, 2, 0, 0, 0),
    ))
    text = render_html(result, lock_path=str(FIXTURES / "coverage.lock"))
    chart = text.split('<h2 id="coverage">')[1].split("</section>", 1)[0]

    assert chart.count('class="bar-lock"') == 1
    assert f'class="bar-lock" style="left:{marker}"' in chart
    assert f'class="axis-tick" style="left:100%">{axis_max}</span>' in chart
    assert "Lockfile baseline: 19 covered lines" in chart
    assert "Lockfile baseline unavailable" in chart
    assert "estimate" not in chart.lower()


@pytest.fixture
def changed_lock(tmp_path: Path) -> Path:
    payload = json.loads((FIXTURES / "coverage.lock").read_bytes())
    payload["files"]["fixtures/hal_qnx.c"]["expected"]["24"] = 1
    lock = tmp_path / "changed.lock"
    lock.write_text(json.dumps(payload), encoding="utf-8")
    return lock


@pytest.mark.parametrize("recorded_digest", [False, True])
def test_html_lock_digest_and_marker_use_the_same_read(
    changed_lock: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorded_digest: bool,
) -> None:
    lock = tmp_path / "selected.lock"
    shutil.copyfile(FIXTURES / "coverage.lock", lock)
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    result = replace(_drift_result(), lock_sha256=digest if recorded_digest else "")
    open_path = Path.open
    reads = 0

    def replace_after_first_open(path: Path, *args, **kwargs):
        nonlocal reads
        handle = open_path(path, *args, **kwargs)
        if path == lock:
            reads += 1
            if reads == 1:
                changed_lock.replace(lock)
        return handle

    monkeypatch.setattr(Path, "open", replace_after_first_open)
    text = render_html(result, lock_path=str(lock))

    assert f"SHA-256 <code>{digest}</code>" in text
    assert 'class="bar-lock" style="left:76%"' in text
    assert "Lockfile baseline: 19 covered lines" in text
    assert reads == 1


def test_html_withholds_baseline_when_disk_differs_from_the_plan(changed_lock: Path) -> None:
    digest = hashlib.sha256((FIXTURES / "coverage.lock").read_bytes()).hexdigest()
    result = replace(_drift_result(), lock_sha256=digest)

    text = render_html(result, lock_path=str(changed_lock))

    assert f"SHA-256 <code>{digest}</code>" in text
    assert 'class="bar-lock"' not in text
    assert 'class="swatch swatch-lock"' not in text
    assert "Lockfile baseline unavailable" in text


def test_html_omits_baseline_marker_for_an_invalid_lock(tmp_path: Path) -> None:
    lock = tmp_path / "invalid.lock"
    lock.write_text("invalid lock data", encoding="utf-8")

    text = render_html(_drift_result(), lock_path=str(lock))

    assert 'class="bar-lock"' not in text
    assert "Lockfile baseline unavailable" in text


def test_html_chart_handles_empty_results_and_zero_executable_lines() -> None:
    empty = render_html(_pass_result())
    assert "No file coverage to chart." in empty
    assert 'class="bar-row"' not in empty

    result = replace(_pass_result(), files=(FileSummary("src/empty.c", 0, 0, 0, 0, 0),))
    populated = render_html(result)
    assert 'class="bar-total" style="width:0%"' in populated
    assert 'class="bar-cov" style="width:0%"' in populated


def test_html_drift_filters_map_to_rows_and_keep_the_six_cell_contract() -> None:
    result = _drift_result()
    text = render_html(result)

    filters = re.findall(r'data-filter="([^"]+)" aria-pressed="([^"]+)"', text)
    assert filters == [
        ("all", "true"), ("never-hit-qnx-only", "false"), ("newly-uncovered", "false"),
        ("covered-but-expected-zero", "false"), ("stale", "false"),
    ]
    assert [
        re.sub(r"<[^>]+>", "", chip)
        for chip in re.findall(r'<button class="chip"[^>]*>(.*?)</button>', text)
    ] == [
        "All (4)", "Never-Hit QNX-Only (!) (1)", "Newly Uncovered (-) (1)",
        "Covered-But-Expected-Zero (+) (1)", "Stale (~) (1)",
    ]
    rows = re.findall(r'<tr data-class="([^"]+)"[^>]*>(.*?)</tr>', text, re.DOTALL)
    assert len(rows) == len(result.drifts)
    for (drift_class, row), drift in zip(rows, result.drifts, strict=True):
        assert drift_class == drift.drift_class
        location = html.escape(f"{drift.file}:{drift.line}", quote=True)
        assert (
            f'<td><button type="button" class="row-inspect" disabled aria-label="Inspect {location}"'
            in row
        )
        cells = [
            html.unescape(re.sub(r"<[^>]+>", "", cell))
            for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.DOTALL)
        ]
        assert cells == [
            DRIFT_SYMBOLS[drift_class], f"{drift.file}:{drift.line}",
            "yes" if drift.qnx_only else "no",
            str(drift.expected) if drift.expected is not None else "n/a",
            str(drift.observed) if drift.observed is not None else "n/a",
            drift.source_text,
        ]


def test_html_drift_inspection_is_inactive_without_javascript() -> None:
    result = _drift_result()
    text = render_html(result)

    buttons = re.findall(r'<button type="button" class="row-inspect"[^>]*>', text)
    assert len(buttons) == len(result.drifts)
    assert all(re.search(r"\sdisabled(?:\s|>)", button) for button in buttons)
    assert re.search(r'<p\b[^>]*id="drift-selection-help"[^>]*\shidden(?:\s|>)', text)
    assert 'aria-describedby="drift-selection-help"' not in text


def test_html_pass_discloses_unchanged_files_without_rendering_a_table() -> None:
    result = replace(
        _pass_result(),
        files=(FileSummary("fixtures/hal_qnx.c", 19, 25, 2, 3, 0),),
    )
    text = render_html(result, lock_path=str(FIXTURES / "coverage.lock"))

    assert "<table" not in text and "Four drift classes:" not in text
    assert not re.search(r'<button\b[^>]*\bdata-filter=', text)
    drift = text.split('<h2 id="drift">')[1].split("</section>", 1)[0]
    assert re.search(r'<details class="unchanged">\s*<summary>.*unchanged file', drift)
    file_details = drift.split("</summary>", 1)[1]
    assert "fixtures/hal_qnx.c" in file_details
    assert re.search(
        r'<span class="badge"[^>]*><svg\b[^>]*><use href="#i-check"/></svg>\[PASS\]</span>',
        file_details,
    )
    assert "19 / 25 lines" in file_details
    assert "QNX-only: 2 / 3" in file_details
    assert "Lockfile baseline: 19 covered lines" in file_details
    assert "±0 vs lock" in file_details
    assert 'data-copy="cmd-file-0"' in file_details


@pytest.mark.parametrize(
    ("repro", "lock_hit", "summary", "delta"),
    [
        ("", 1, "0 drift lines vs coverage.lock", "±0 vs lock"),
        ("cove plan --file 'src/file with spaces.c'", 1, "0 drift lines in the selected scope",
         "±0 vs lock"),
        ("cove plan '--file=src/file with spaces.c'", 1, "0 drift lines in the selected scope",
         "±0 vs lock"),
        ("cove plan --fi unlisted.c", 1, "0 drift lines in the selected scope", "±0 vs lock"),
        ("cove plan --fil=unlisted.c", 1, "0 drift lines in the selected scope", "±0 vs lock"),
        ("cove plan --f unlisted.c", 1, "0 drift lines in the selected scope", "±0 vs lock"),
        ("", 2, "0 drift lines in the selected scope", "-1 vs lock"),
    ],
)
def test_html_pass_separates_zero_drift_from_measured_coverage(
    repro: str, lock_hit: int, summary: str, delta: str,
) -> None:
    result = replace(
        _pass_result(), repro_command=repro, qnx_only_hit=1, qnx_only_total=2,
        qnx_only_lock_hit=lock_hit,
    )

    text = render_html(result)
    verdict = text.split('<section class="verdict"', 1)[1].split("</section>", 1)[0]

    assert summary in verdict
    assert "Coverage matches the lockfile" not in verdict
    assert f"QNX-only coverage: 50.0% ({(1 - lock_hit) * 50:+.1f} pp vs lock)" in verdict
    assert delta in text


@pytest.mark.parametrize(("name", "escaped_name"), [
    ("custom.lock", "custom.lock"), ("base<&>.lock", "base&lt;&amp;&gt;.lock"),
])
def test_html_pass_headline_names_the_selected_lockfile(name: str, escaped_name: str) -> None:
    text = render_html(_pass_result(), lock_path=f"baselines/{name}")
    headline = text.split('id="verdict-title">', 1)[1].split("</h1>", 1)[0]

    assert headline.endswith(f" 0 drift lines vs {escaped_name}")


def test_cli_html_report_records_the_selected_lock_sha256_and_baseline(
    changed_lock: Path, tmp_path: Path,
) -> None:
    report = tmp_path / "report.html"
    digest = hashlib.sha256(changed_lock.read_bytes()).hexdigest()
    assert digest != hashlib.sha256((FIXTURES / "coverage.lock").read_bytes()).hexdigest()
    completed = subprocess.run(
        [sys.executable, "-m", "cove", "plan", "--demo", "--lock", str(changed_lock),
         "--html", str(report)],
        cwd=ROOT, capture_output=True, text=True, check=False, timeout=15,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )

    assert completed.returncode == 1, completed.stderr
    assert "HTML report:" in completed.stdout
    text = report.read_text(encoding="utf-8")
    assert f"SHA-256 <code>{digest}</code>" in text
    assert 'class="bar-lock" style="left:80%"' in text
    assert "Lockfile baseline: 20 covered lines" in text


def test_html_digest_is_unavailable_if_the_selected_lock_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = tmp_path / "unreadable.lock"
    shutil.copyfile(FIXTURES / "coverage.lock", lock)
    open_path = Path.open

    def deny_selected_lock(path: Path, *args, **kwargs):
        if path == lock:
            raise PermissionError("lockfile is unreadable")
        return open_path(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", deny_selected_lock)

    text = render_html(_drift_result(), lock_path=str(lock))

    assert "SHA-256 <code>not recorded</code>" in text
    assert 'class="bar-lock"' not in text


def test_html_report_escapes_paths_source_lines_and_commands() -> None:
    hostile = PlanResult(
        verdict="DRIFT",
        exit_code=1,
        demo_mode=True,
        run1_total_hits=1,
        run2_total_hits=1,
        qnx_only_hit=0,
        qnx_only_total=1,
        qnx_only_lock_hit=0,
        divergences=(),
        drifts=(
            DriftItem(
                drift_class="never-hit-qnx-only",
                file='src/<script>alert("path")</script>.c',
                line=7,
                expected=1,
                observed=0,
                qnx_only=True,
                source_text='if (x < 1) puts("</code><script>alert(\'xss\')</script>");',
            ),
        ),
        files=(FileSummary('src/<script>alert("path")</script>.c', 0, 1, 0, 1, 1),),
        repro_command='cove plan --file "<script>alert(1)</script>"',
        lock_sha256='"><script>alert("hash")</script>',
    )

    lock_path = '"><svg onload="alert(1)"> &.lock'
    text = render_html(hostile, lock_path=lock_path)

    assert "<script>alert" not in text
    assert "&lt;script&gt;alert(" in text
    assert "src/&lt;script&gt;alert(&quot;path&quot;)&lt;/script&gt;.c" in text
    assert "&quot;&lt;/code&gt;&lt;script&gt;" in text
    assert "cove plan --file &quot;&lt;script&gt;" in text
    assert "<svg onload=" not in text
    assert html.escape(lock_path, quote=True) in text
    assert html.escape(hostile.lock_sha256, quote=True) in text
    assert f'aria-label="{html.escape(hostile.files[0].file, quote=True)}"' in text
    location = html.escape(f"{hostile.drifts[0].file}:7", quote=True)
    assert f'aria-label="Inspect {location}"' in text
    assert shlex.split(_commands(text, "cmd-file-0")) == [
        "cove", "plan", "--demo", f"--lock={lock_path}", f"--file={hostile.files[0].file}"
    ]


def test_html_report_embeds_copyable_repro_apply_and_undo_commands() -> None:
    text = render_html(_drift_result())

    assert "python3 -m cove plan --demo --lock fixtures/coverage.lock" in text
    assert "cove apply" in text
    assert "cove undo" in text
    assert 'data-copy="cmd-repro"' in text
    assert 'data-copy="cmd-apply"' in text
    assert 'data-copy="cmd-undo"' in text
    assert 'id="cmd-repro"' in text
    assert 'id="cmd-apply"' in text
    assert 'id="cmd-undo"' in text


def _commands(text: str, element_id: str) -> str:
    match = re.search(rf'<code id="{element_id}" class="cmd">(.*?)</code>', text)
    assert match is not None, f"missing {element_id}"
    return html.unescape(match.group(1))


def test_html_apply_and_undo_quote_the_actual_selected_lock_path() -> None:
    lock = "fixtures/dir with space/co&ver \"x\"/coverage.lock"

    text = render_html(_drift_result(), lock_path=lock)

    # The page shows the shell-quoted command; a copy-paste replays the args.
    assert shlex.split(_commands(text, "cmd-apply")) == [
        "cove", "apply", "--demo", f"--lock={lock}",
    ]
    assert shlex.split(_commands(text, "cmd-undo")) == [
        "cove", "undo", f"--lock={lock}",
    ]
    # Escaping happens after quoting, so the lock path cannot inject markup.
    assert 'co&amp;ver &quot;x&quot;' in text


def test_html_apply_drops_demo_flag_for_a_live_plan() -> None:
    text = render_html(_pass_result(), lock_path="ci/coverage.lock")

    assert shlex.split(_commands(text, "cmd-apply")) == [
        "cove", "apply", "--lock=ci/coverage.lock",
    ]


def test_html_defaults_to_coverage_lock_for_a_nonexistent_lock_path_omitted_plan() -> None:
    result = PlanResult(
        verdict="PASS", exit_code=0, demo_mode=True, run1_total_hits=0,
        run2_total_hits=0, qnx_only_hit=0, qnx_only_total=0, qnx_only_lock_hit=0,
        divergences=(), drifts=(), files=(), repro_command="cove plan",
    )

    text = render_html(result)

    assert "--lock=fixtures/coverage.lock" in _commands(text, "cmd-apply")
    assert shlex.split(_commands(text, "cmd-demo-replay")) == [
        "python3", "-m", "cove", "plan", "--demo", "--lock=fixtures/coverage.lock",
    ]


def test_html_offers_a_copyable_plan_command_for_every_file() -> None:
    base = _drift_result()
    result = replace(
        base,
        files=(
            FileSummary("fixtures/hal_qnx.c", 1, 1, 0, 0, 4),
            FileSummary("fixtures/other file.c", 1, 1, 0, 0, 0),
        ),
    )

    text = render_html(result, lock_path="fixtures/coverage.lock")

    for index, file in enumerate(("fixtures/hal_qnx.c", "fixtures/other file.c")):
        assert shlex.split(_commands(text, f"cmd-file-{index}")) == [
            "cove", "plan", "--demo", "--lock=fixtures/coverage.lock", f"--file={file}",
        ]
        assert f'data-copy="cmd-file-{index}"' in text


def test_html_joins_lock_and_file_with_equals_so_dashed_paths_stay_values() -> None:
    base = _drift_result()
    result = replace(base, files=(FileSummary("-baseline.lock", 1, 1, 0, 0, 4),))

    text = render_html(result, lock_path="-baseline.lock")

    for element_id in ("cmd-apply", "cmd-undo", "cmd-file-0"):
        assert "--lock=-baseline.lock" in _commands(text, element_id)
    assert "--file=-baseline.lock" in _commands(text, "cmd-file-0")


def test_html_demo_banner_is_visible_for_a_demo_result() -> None:
    text = render_html(_drift_result())

    banner = re.search(r"<[^>]*id=\"demo-banner\"[^>]*>", text)
    assert banner is not None
    assert "DEMO MODE: CACHED QNX 8.0 FIXTURE" in text
    assert "hidden" not in banner.group(0)
    body = text.split(banner.group(0), 1)[1].split("</header>", 1)[0]
    assert _commands(body, "cmd-demo-replay") == _drift_result().repro_command
    assert 'data-copy="cmd-demo-replay"' in body


@pytest.mark.parametrize(("build_result", "unstable"), [
    (_drift_result, False), (_unstable_result, True),
])
def test_html_demo_replays_the_correct_cached_harvests(build_result, unstable: bool) -> None:
    lock = "fixtures/custom baseline.lock"
    result = replace(build_result(), repro_command="")
    text = render_html(result, lock_path=lock)
    meta = text.split('<dl class="meta"', 1)[1].split("</dl>", 1)[0]

    assert "Cached fixture replay" in meta
    assert "fixtures/harvest_run1.json" in meta
    run2 = "harvest_run2_unstable.json" if unstable else "harvest_run2.json"
    assert f"fixtures/{run2}" in meta
    args = shlex.split(_commands(text, "cmd-demo-replay"))
    assert args[:5] == ["python3", "-m", "cove", "plan", "--demo"]
    assert ("--demo-unstable" in args) == unstable
    assert f"--lock={lock}" in args


@pytest.mark.parametrize("flag", ["--demo-unstable", "--demo-u", "--demo-"])
def test_html_header_names_the_unstable_fixture_even_when_harvests_match(flag: str) -> None:
    result = _drift_result()
    result = replace(result, repro_command=f"{result.repro_command} {flag}")

    text = render_html(result)
    meta = text.split('<dl class="meta"', 1)[1].split("</dl>", 1)[0]

    assert "<dd><code>fixtures/harvest_run2_unstable.json</code></dd>" in meta
    assert "fixtures/harvest_run2.json" not in meta
    assert _commands(text, "cmd-demo-replay") == result.repro_command


def test_html_replay_commands_preserve_unstable_harvest_selection() -> None:
    result = _drift_result()
    text = render_html(replace(result, repro_command=f"{result.repro_command} --demo-u"))
    parser = _parser()
    unstable = {}
    for element_id in ("cmd-demo-replay", "cmd-inspector", "cmd-file-0"):
        argv = shlex.split(_commands(text, element_id))
        args = parser.parse_args(argv[argv.index("cove") + 1 :])
        assert args.command == "plan" and args.demo is True
        unstable[element_id] = args.demo_unstable

    assert unstable == {"cmd-demo-replay": True, "cmd-inspector": True, "cmd-file-0": True}
    apply = parser.parse_args(shlex.split(_commands(text, "cmd-apply"))[1:])
    assert apply.command == "apply" and apply.demo is True


def test_html_unstable_verdict_preserves_the_unstable_option_in_file_plans() -> None:
    result = replace(_unstable_result(), files=_drift_result().files)
    text = render_html(result)

    args = _parser().parse_args(shlex.split(_commands(text, "cmd-file-0"))[1:])
    assert args.demo_unstable is True


@pytest.mark.parametrize("debug_serial", [False, True])
def test_html_header_lists_only_effective_live_inputs(debug_serial: bool) -> None:
    image = 'build/<serial & debug>.ifs'
    result = replace(_pass_result(), repro_command=f"cove plan --ifs '{image}'")
    text = render_html(
        result, live={"ifs": Path(image), "transport": "tcp", "timeout": 27,
                      "debug_serial": debug_serial},
    )
    meta = text.split('<dl class="meta"', 1)[1].split("</dl>", 1)[0]

    for value in ("--ifs", html.escape(image), "--transport", "tcp", "--timeout", "27"):
        assert value in meta
    assert ("--debug-serial" in meta) == debug_serial
    assert "fixtures/harvest_run" not in meta
    args = shlex.split(_commands(text, "cmd-demo-replay"))
    assert "--demo" in args and "--ifs" not in args


def test_html_demo_banner_stays_hidden_until_query_flag_for_a_live_result() -> None:
    text = render_html(_pass_result())

    banner = re.search(r"<[^>]*id=\"demo-banner\"[^>]*>", text)
    assert banner is not None
    assert banner.group(0).endswith(" hidden>")
    # The inline script must reveal the same banner when opened with `?demo=1`.
    assert "URLSearchParams" in text
    assert "get('demo')" in text
    assert "DEMO MODE: CACHED QNX 8.0 FIXTURE" in text


def test_html_embedded_script_unhides_the_banner_only_with_demo_flag(
    tmp_path: Path,
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to execute the embedded report script")

    text = render_html(_pass_result())
    script = re.search(r"<script>\n(.*?)</script>", text, re.DOTALL)
    assert script is not None

    harness = tmp_path / "run_script.js"
    harness.write_text(
        "const src = " + json.dumps(script.group(1)) + ";\n"
        "function run(search) {\n"
        "  const banner = { hidden: true };\n"
        "  globalThis.location = { search };\n"
        "  globalThis.document = {\n"
        "    getElementById: (id) => (id === 'demo-banner' ? banner : null),\n"
        "    querySelectorAll: () => [],\n"
        "  };\n"
        "  new Function(src)();\n"
        "  return banner.hidden;\n"
        "}\n"
        "process.stdout.write(JSON.stringify({"
        "withFlag: run('?demo=1'), without: run('')}));\n",
        encoding="utf-8",
    )

    completed = subprocess.run(
        [node, str(harness)], capture_output=True, text=True, check=True
    )
    hidden = json.loads(completed.stdout)

    assert hidden == {"withFlag": False, "without": True}


def test_html_source_with_closing_code_tag_cannot_break_out_of_the_block() -> None:
    hostile = PlanResult(
        verdict="DRIFT",
        exit_code=1,
        demo_mode=False,
        run1_total_hits=1,
        run2_total_hits=1,
        qnx_only_hit=0,
        qnx_only_total=0,
        qnx_only_lock_hit=0,
        divergences=(),
        drifts=(
            DriftItem(
                drift_class="newly-uncovered",
                file="src/x.c",
                line=1,
                expected=1,
                observed=0,
                qnx_only=False,
                source_text="</td></tr></table><script>alert(1)</script>",
            ),
        ),
        files=(),
        repro_command="",
    )

    text = render_html(hostile)

    assert "<script>alert(1)" not in text
    assert "&lt;/td&gt;&lt;/tr&gt;&lt;/table&gt;&lt;script&gt;" in text
    inspector = text.split('id="drift-inspector"', 1)[1]
    assert html.escape(hostile.drifts[0].source_text, quote=True) in inspector
    assert "--file=src/x.c" in inspector


def test_html_unstable_lists_divergences_and_withholds_coverage_and_drift() -> None:
    result = replace(_unstable_result(), files=_drift_result().files)
    text = render_html(result)

    assert "[UNSTABLE]" in text
    assert "fixtures/hal_qnx.c:42" in text
    assert "run 1: 1 hit" in text
    assert "run 2: 2 hits" in text
    assert "run 1: 0 hits" in text
    assert "run 2: 1 hit" in text
    assert "drift diff blocked" in text.lower()
    assert text.count("<table>") == 1
    assert "<caption>Dual-harvest divergence</caption>" in text
    table = text.split("<caption>Dual-harvest divergence</caption>", 1)[1].split("</table>")[0]
    assert all(row.count("<td>") == 3 for row in re.findall(r"<tr>(<td>.*?)</tr>", table))
    assert "Four drift classes:" not in text
    assert "No file coverage to chart." not in text
    assert 'class="bar-row"' not in text
    assert 'class="panel withheld" aria-labelledby="coverage"' in text
    assert 'class="panel withheld" aria-labelledby="drift"' in text
    chart = text.split('<h2 id="coverage">')[1].split("</section>")[0]
    assert "Coverage withheld" in chart and "both harvests" in chart
    drift = text.split('<h2 id="drift">')[1].split("</section>")[0]
    assert '<div class="blocked-note">' in drift
    assert '<h3 id="inspector-title">Source Drift Inspector</h3>' in drift
    assert "<table" not in drift
    assert "<caption" not in drift


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        if not Path(driver.firefox.executable_path).is_file():
            pytest.skip("Playwright Firefox is required for report interaction tests")
        with driver.firefox.launch(firefox_user_prefs={
            "dom.events.asyncClipboard.readText": True,
            "dom.events.testing.asyncClipboard": True,
        }) as firefox:
            yield firefox


@pytest.fixture
def page(browser):
    with browser.new_context(color_scheme="light") as context:
        errors: list[str] = []
        requests: list[str] = []
        tab = context.new_page()
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
        tab.on("request", lambda request: requests.append(request.url))
        yield tab
        assert errors == []
        assert [url for url in requests if not url.startswith(("file:", "data:"))] == []


def test_browser_theme_clears_the_override_and_follows_os_changes(page, tmp_path: Path) -> None:
    from playwright.sync_api import expect

    report = tmp_path / "report.html"
    report.write_text(render_html(_drift_result()), encoding="utf-8")
    page.goto(report.as_uri())
    light = page.get_by_role("button", name="Light")
    dark = page.get_by_role("button", name="Dark")

    expect(light).to_have_attribute("aria-pressed", "true")
    dark.click()
    expect(dark).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("localStorage.getItem('cove-theme')") == "dark"
    page.reload()
    expect(dark).to_have_attribute("aria-pressed", "true")
    dark_href = page.locator('link[rel="icon"]').get_attribute("href")

    light.click()
    expect(light).to_have_attribute("aria-pressed", "true")
    expect(dark).to_have_attribute("aria-pressed", "false")
    assert page.locator("html").get_attribute("data-theme") is None
    assert page.evaluate("localStorage.getItem('cove-theme')") is None
    favicon = page.locator("#favicon")
    light_href = favicon.get_attribute("href")
    assert light_href and light_href != dark_href
    assert "#1D4ED8" in unquote(light_href)
    theme_color = page.locator('meta[name="theme-color"]')
    expect(theme_color).to_have_attribute("content", "#FFFFFF")

    page.emulate_media(color_scheme="dark")
    expect(dark).to_have_attribute("aria-pressed", "true")
    expect(light).to_have_attribute("aria-pressed", "false")
    expect(favicon).to_have_attribute("href", dark_href)
    expect(theme_color).to_have_attribute("content", "#0F172A")
    assert page.locator("html").get_attribute("data-theme") is None
    assert page.evaluate("localStorage.getItem('cove-theme')") is None


def test_browser_filters_rows_selects_details_and_copies_file_command(page, tmp_path: Path) -> None:
    from playwright.sync_api import expect

    result = _drift_result()
    second = replace(result.drifts[1], file="src/another '<file>'.c", source_text="a < b && c")
    result = replace(
        result, drifts=(result.drifts[0], second, *result.drifts[2:]),
        repro_command=f"{result.repro_command} --demo-u",
    )
    lock = str(FIXTURES / "coverage.lock")
    report = tmp_path / "report.html"
    report.write_text(render_html(result, lock_path=lock), encoding="utf-8")
    page.goto(report.as_uri())

    rows = page.locator("#drift-rows tr")
    inspector = page.locator("#drift-inspector")
    selection_help = page.locator("#drift-selection-help")
    expect(selection_help).to_be_visible()
    expect(page.get_by_role("region", name="Drift lines")).to_have_accessible_description(
        "Select a row to inspect its source."
    )
    expect(rows.locator(".row-inspect:enabled")).to_have_count(len(result.drifts))
    expect(inspector).to_be_visible()
    expect(inspector).to_contain_text("fixtures/hal_qnx.c:39")
    expect(inspector).to_contain_text("Newly Uncovered")
    expect(inspector).to_contain_text("return hal_post();")

    for drift_class in (*DRIFT_SYMBOLS, "all"):
        chip = page.locator(f'button[data-filter="{drift_class}"]')
        chip.click()
        expect(chip).to_have_attribute("aria-pressed", "true")
        expect(page.locator('#drift-filters [aria-pressed="true"]')).to_have_count(1)
        expected = [drift.drift_class for drift in result.drifts
                    if drift_class in ("all", drift.drift_class)]
        assert rows.filter(visible=True).evaluate_all("(rows) => rows.map(row => row.dataset.class)") == expected

    covered = rows.nth(1).get_by_role("button", name=f"Inspect {second.file}:{second.line}", exact=True)
    covered.click()
    expect(inspector).to_contain_text(f"{second.file}:{second.line}")
    expect(inspector).to_contain_text("Covered-But-Expected-Zero")
    expect(inspector.locator("#inspector-expected")).to_have_text("0")
    expect(inspector.locator("#inspector-observed")).to_have_text("1")
    expect(inspector).to_contain_text(second.source_text)
    copy = inspector.locator('button[data-copy="cmd-inspector"]')
    copy.click()
    expect(copy).to_contain_text("Copied")
    assert shlex.split(page.evaluate("navigator.clipboard.readText()")) == [
        "cove", "plan", "--demo", "--demo-unstable", f"--lock={lock}", f"--file={second.file}",
    ]
    stale = rows.nth(2).get_by_role("button", name="Inspect fixtures/hal_qnx.c:999", exact=True)
    stale.press("Enter", timeout=1_000)
    expect(inspector).to_contain_text("fixtures/hal_qnx.c:999")
    missed = rows.nth(3).get_by_role("button", name="Inspect fixtures/hal_qnx.c:57", exact=True)
    page.keyboard.press("Tab")
    expect(missed).to_be_focused()
    missed.press("Space")
    expect(inspector).to_contain_text("fixtures/hal_qnx.c:57")
    expect(rows.nth(3)).to_have_attribute("aria-current", "true")
    expect(rows.nth(3)).to_have_js_property("tabIndex", -1)

    subset = tmp_path / "subset.html"
    subset.write_text(render_html(replace(result, drifts=result.drifts[:1])), encoding="utf-8")
    page.goto(subset.as_uri())
    page.locator('button[data-filter="stale"]').click()
    expect(rows.filter(visible=True)).to_have_count(0)
    expect(page.get_by_text("No drift items in this class.")).to_be_visible()
    expect(inspector).to_be_hidden()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_browser_pressed_drift_filter_stays_distinct_from_hover(page, tmp_path: Path, theme: str) -> None:
    from playwright.sync_api import expect

    report = tmp_path / "report.html"
    report.write_text(render_html(_drift_result()), encoding="utf-8")
    page.emulate_media(color_scheme=theme)
    page.goto(report.as_uri())

    filters = page.get_by_role("group", name="Filter drift by class")
    selected = filters.get_by_role("button", name="Newly Uncovered (-) (1)", exact=True)
    hovered = filters.get_by_role("button", name="Never-Hit QNX-Only (!) (1)", exact=True)
    selected.click()
    hovered.hover()
    expect(selected).to_have_attribute("aria-pressed", "true")
    expect(hovered).to_have_attribute("aria-pressed", "false")
    assert hovered.evaluate("(chip) => chip.matches(':hover')")

    expect(selected.locator('svg:has(use[href="#i-check"])')).to_be_visible(timeout=1_000)
    expect(filters.locator("svg:visible")).to_have_count(1)
    assert selected.evaluate("(chip) => getComputedStyle(chip).boxShadow") != hovered.evaluate(
        "(chip) => getComputedStyle(chip).boxShadow"
    )


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_browser_selected_drift_row_stays_distinct_from_hover(page, tmp_path: Path, theme: str) -> None:
    from playwright.sync_api import expect

    report = tmp_path / "report.html"
    report.write_text(render_html(_drift_result()), encoding="utf-8")
    page.emulate_media(color_scheme=theme)
    page.goto(report.as_uri())

    rows = page.locator("#drift-rows tr")
    selected, hovered = rows.nth(1), rows.nth(0)
    selected.click()
    hovered.hover()
    expect(selected).to_have_attribute("aria-current", "true")
    assert hovered.evaluate("(row) => row.matches(':hover')")

    selected_cell = selected.locator("td").first
    expect(selected_cell).to_have_css("border-inline-start-width", "4px", timeout=1_000)
    expect(selected_cell).to_have_css("border-inline-start-style", "solid")
    expect(hovered.locator("td").first).to_have_css("border-inline-start-color", "rgba(0, 0, 0, 0)")
    marker_color = selected_cell.evaluate("(cell) => getComputedStyle(cell).borderInlineStartColor")
    panel_color = page.locator('section[aria-labelledby="drift"]').evaluate(
        "(panel) => getComputedStyle(panel).backgroundColor"
    )
    cell_color = selected_cell.evaluate("(cell) => getComputedStyle(cell).backgroundColor")

    def luminance(color: str) -> float:
        channels = [int(channel) / 255 for channel in re.findall(r"\d+", color)]
        red, green, blue = (
            value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        )
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    for background in (panel_color, cell_color):
        darker, lighter = sorted((luminance(marker_color), luminance(background)))
        assert (lighter + 0.05) / (darker + 0.05) >= 3, (theme, marker_color, background)


def test_browser_drift_severity_uses_the_approved_colors(page, tmp_path: Path) -> None:
    from playwright.sync_api import expect

    report = tmp_path / "report.html"
    report.write_text(render_html(_drift_result()), encoding="utf-8")
    page.goto(report.as_uri())

    for drift_class in DRIFT_SYMBOLS:
        fail = drift_class in ("newly-uncovered", "never-hit-qnx-only")
        ink = "rgb(185, 28, 28)" if fail else "rgb(133, 77, 14)"
        background = "rgb(254, 242, 242)" if fail else "rgb(254, 252, 232)"
        chip = page.locator(f'button[data-filter="{drift_class}"]')
        symbol = page.locator(f'tr[data-class="{drift_class}"] .symbol')
        for element in (chip, symbol):
            expect(element).to_have_css("color", ink, timeout=1_000)
            expect(element).to_have_css("background-color", background, timeout=1_000)


def test_browser_pass_long_lockfile_name_reflows_at_320px(page, tmp_path: Path) -> None:
    from playwright.sync_api import expect

    lock = tmp_path / ("x" * 64 + ".lock")
    shutil.copyfile(FIXTURES / "coverage.lock", lock)
    report = tmp_path / "pass.html"
    report.write_text(render_html(_pass_result(), lock_path=str(lock)), encoding="utf-8")
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(report.as_uri())

    title = page.locator(".v-title")
    drift = page.locator('section[aria-labelledby="drift"]')
    message = drift.locator("p.empty")
    expect(title).to_have_text(f"[PASS] 0 drift lines vs {lock.name}")
    expect(message).to_have_text(f"0 drift lines vs {lock.name}.")
    for element in (title, drift, message, page.locator("html")):
        scroll_width, client_width = element.evaluate("(node) => [node.scrollWidth, node.clientWidth]")
        assert scroll_width <= min(320, client_width), (element, scroll_width, client_width)


def test_browser_pass_unstable_and_demo_query(page, tmp_path: Path) -> None:
    from playwright.sync_api import expect

    report = tmp_path / "pass.html"
    passed = replace(_pass_result(), files=(FileSummary("fixtures/hal_qnx.c", 19, 25, 2, 3, 0),))
    lock = tmp_path / "custom.lock"
    shutil.copyfile(FIXTURES / "coverage.lock", lock)
    report.write_text(render_html(passed, lock_path=str(lock)), encoding="utf-8")
    page.goto(report.as_uri())
    expect(page.get_by_role("heading", name="[PASS] 0 drift lines vs custom.lock")).to_be_visible(timeout=1_000)
    banner = page.locator("#demo-banner")
    expect(banner).to_be_hidden()
    page.get_by_text("1 unchanged file", exact=True).click()
    expect(page.locator("#cmd-file-0")).to_be_visible()
    expect(page.locator('section[aria-labelledby="drift"] table')).to_have_count(0)
    page.goto(report.as_uri() + "?demo=1")
    expect(banner).to_be_visible()
    expect(banner.get_by_role("button", name=re.compile("Copy"))).to_be_visible()

    unstable = tmp_path / "unstable.html"
    unstable.write_text(render_html(_unstable_result()), encoding="utf-8")
    page.goto(unstable.as_uri())
    expect(banner).to_be_visible()
    expect(banner.locator("code.cmd")).to_contain_text("--demo-unstable")
    expect(page.locator("table")).to_have_count(1)
    expect(page.get_by_text("Coverage withheld", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Source Drift Inspector", exact=True)).to_be_visible()
    expect(page.get_by_text("Drift diff blocked.", exact=True)).to_be_visible()
