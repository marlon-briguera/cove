"""Behaviour tests for the Terraform-style CLI plan and the escaped HTML report."""

import re
from pathlib import Path

from cove.demo import load_demo_harvests
from cove.models import (
    DivergenceItem,
    DriftItem,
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

    lowered = text.lower()
    assert text.startswith("<!DOCTYPE html>")
    assert "<link" not in lowered
    assert "<script src" not in lowered
    assert "http://" not in text and "https://" not in text
    assert "@import" not in lowered
    assert re.search(r'(src|href)="(https?:)?//', text) is None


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
        files=(),
        repro_command='cove plan --file "<script>alert(1)</script>"',
    )

    text = render_html(hostile)

    assert "<script>alert" not in text
    assert "&lt;script&gt;alert(" in text
    assert "src/&lt;script&gt;alert(&quot;path&quot;)&lt;/script&gt;.c" in text
    assert "&quot;&lt;/code&gt;&lt;script&gt;" in text
    assert "cove plan --file &quot;&lt;script&gt;" in text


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
    assert "<table" not in text.split("<h2 id=\"drift\">")[1].split("</section>")[0]
