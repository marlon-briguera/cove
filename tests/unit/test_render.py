"""Behaviour tests for the Terraform-style CLI plan and the escaped HTML report."""

import html
import json
import re
import shlex
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote

import pytest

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
    for card, label in zip(cards, (
        "QNX-Only Hit", "Drift Items", "Dual-Harvest Status", "Lockfile Baseline"
    ), strict=True):
        assert f"<h3>{label}</h3>" in card
    assert f">{drift_value}<" in cards[1]
    assert confirmation in cards[2]
    assert digest in cards[3]
    if verdict == "DRIFT":
        assert "66.7%" in cards[0] and "+33.3 pp" in cards[0]
        title = text.split('id="verdict-title">', 1)[1].split("</h1>", 1)[0]
        assert "QNX-only coverage" in title
        assert "66.7%" in title and "+33.3 pp" in title


def test_html_chart_uses_one_zero_based_scale_and_plan_files_only() -> None:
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
    text = render_html(result)
    chart = text.split('<h2 id="coverage">')[1].split("</section>", 1)[0]

    assert re.search(r'class="axis-tick" style="left:0%">0</span>', chart)
    assert re.search(r'class="axis-tick" style="left:100%">20</span>', chart)
    assert chart.count('class="bar-row"') == len(result.files)
    for index, file, total_width, covered_width, marker in (
        (0, "src/reader.c", "100%", "60%", "65%"),
        (1, "src/writer.c", "50%", "0%", "0%"),
    ):
        row = chart.split('class="bar-row"')[index + 1].split("</li>", 1)[0]
        assert file in row
        assert f'class="bar-total" style="width:{total_width}"' in row
        assert f'class="bar-cov" style="width:{covered_width}"' in row
        assert f'class="bar-lock" style="left:{marker}"' in row
        assert f'tabindex="0" role="img" aria-label="{file}"' in row
        assert f'aria-describedby="bar-tip-{index}"' in row
        assert f'id="bar-tip-{index}" class="tip" role="tooltip"' in row
    assert "Lockfile baseline estimate" in chart
    assert "fixtures/hal_qnx.c" not in chart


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
    assert re.findall(r'<button class="chip"[^>]*>(.*?)</button>', text) == [
        "All (4)", "Never-Hit QNX-Only (!) (1)", "Newly Uncovered (-) (1)",
        "Covered-But-Expected-Zero (+) (1)", "Stale (~) (1)",
    ]
    rows = re.findall(r'<tr data-class="([^"]+)">(.*?)</tr>', text, re.DOTALL)
    assert len(rows) == len(result.drifts)
    for (drift_class, row), drift in zip(rows, result.drifts, strict=True):
        assert drift_class == drift.drift_class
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


def test_html_pass_discloses_unchanged_files_without_rendering_a_table() -> None:
    result = replace(
        _pass_result(),
        files=(FileSummary("src/unchanged.c", 3, 4, 0, 0, 0),),
    )
    text = render_html(result)

    assert "<table" not in text and "Four drift classes:" not in text
    assert not re.search(r'<button\b[^>]*\bdata-filter=', text)
    drift = text.split('<h2 id="drift">')[1].split("</section>", 1)[0]
    assert re.search(r'<details class="unchanged">\s*<summary>.*unchanged file', drift)
    assert "src/unchanged.c" in drift.split("</summary>", 1)[1]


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


def test_html_demo_banner_stays_hidden_until_query_flag_for_a_live_result() -> None:
    text = render_html(_pass_result())

    banner = re.search(r"<[^>]*id=\"demo-banner\"[^>]*>", text)
    assert banner is not None
    assert "hidden" in banner.group(0)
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


def test_html_unstable_lists_divergences_and_withholds_the_drift_table() -> None:
    text = render_html(_unstable_result())

    assert "[UNSTABLE]" in text
    assert "fixtures/hal_qnx.c:42" in text
    assert "run 1: 1 hit" in text
    assert "run 2: 2 hits" in text
    assert "run 1: 0 hits" in text
    assert "run 2: 1 hit" in text
    assert "drift diff blocked" in text.lower()
    assert text.count("<table>") == 1
    assert "<caption>Dual-harvest divergence</caption>" in text
    assert "Four drift classes:" not in text
    drift = text.split('<h2 id="drift">')[1].split("</section>")[0]
    assert '<div class="blocked-note">' in drift
    assert "<table" not in drift
