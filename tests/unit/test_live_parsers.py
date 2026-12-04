"""The live suite's exact-parsers must fail closed, not silently drop rows.

Live QEMU is not needed: these exercise the HTML/CLI parsers directly, so the
checks still run on a host without the QNX SDP.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "integration" / "test_live_qemu.py"
_spec = importlib.util.spec_from_file_location("_live_qemu_parsers", _PATH)
assert _spec is not None and _spec.loader is not None
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


def _drift(row: str) -> str:
    return (
        "<table><caption>Four drift classes: newly-uncovered (-), "
        "covered-but-expected-zero (+), stale (~), never-hit-qnx-only (!)</caption>"
        f"<tbody>{row}</tbody></table>"
    )


def _divergence(row: str) -> str:
    return (
        "<table><caption>Dual-harvest divergence</caption>"
        f"<tbody>{row}</tbody></table>"
    )


GOOD_DRIFT = (
    "<tr><td>-</td><td><code>fixtures/hal_qnx.c:39</code></td><td>no</td>"
    "<td>1</td><td>0</td><td>return hal_post();</td></tr>"
)


def test_a_well_formed_row_parses() -> None:
    assert live._html_drift_rows(_drift(GOOD_DRIFT)) == [
        ("-", "fixtures/hal_qnx.c:39")
    ]
    assert live._html_divergence_entries(
        _divergence(
            "<tr><td><code>fixtures/hal_qnx.c:42</code></td>"
            "<td>run 1: 1 hit</td><td>run 2: 2 hits</td></tr>"
        )
    ) == [("fixtures/hal_qnx.c", 42, 1, 2)]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param("<tr></tr>", id="empty-row"),
        pytest.param(GOOD_DRIFT.replace("<td>-</td>", "<td>?</td>"), id="symbol"),
        pytest.param(GOOD_DRIFT.replace("<td>no</td>", ""), id="cell-count"),
        pytest.param(GOOD_DRIFT.replace("</tr>", ""), id="unclosed-tr"),
        pytest.param(GOOD_DRIFT.replace("</td>", "", 1), id="unclosed-td"),
        pytest.param(
            GOOD_DRIFT.replace("hal_qnx.c:39", "hal_qnx.c"), id="location"
        ),
    ],
)
def test_a_malformed_drift_row_raises(row: str) -> None:
    with pytest.raises(AssertionError):
        live._html_drift_rows(_drift(row))


@pytest.mark.parametrize(
    "row",
    [
        pytest.param("<tr><td>fixtures/hal_qnx.c:42</td></tr>", id="cell-count"),
        pytest.param(
            "<tr><td>fixtures/hal_qnx.c:42</td><td>run 1: 1</td>"
            "<td>run 2: 2 hits</td></tr>",
            id="count-format",
        ),
        pytest.param("<tr></tr>", id="empty-row"),
    ],
)
def test_a_malformed_divergence_row_raises(row: str) -> None:
    with pytest.raises(AssertionError):
        live._html_divergence_entries(_divergence(row))


def test_an_unstable_report_must_have_exactly_one_divergence_table() -> None:
    with pytest.raises(AssertionError):
        live._html_divergence_entries("<table><caption>Dual-harvest divergence</caption><tbody></tbody></table>" * 2)


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(GOOD_DRIFT.replace("</td>", "</th>", 1), id="td-closed-by-th"),
        pytest.param(
            GOOD_DRIFT.replace("<td>-</td>", "<th>-</td>"), id="th-closed-by-td"
        ),
    ],
)
def test_a_mismatched_cell_tag_in_a_drift_row_raises(row: str) -> None:
    with pytest.raises(ValueError, match="closes a"):
        live._html_drift_rows(_drift(row))


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            "<tr><td><code>fixtures/hal_qnx.c:42</code></th>"
            "<td>run 1: 1 hit</td><td>run 2: 2 hits</td></tr>",
            id="td-closed-by-th",
        ),
        pytest.param(
            "<tr><th><code>fixtures/hal_qnx.c:42</code></td>"
            "<td>run 1: 1 hit</td><td>run 2: 2 hits</td></tr>",
            id="th-closed-by-td",
        ),
    ],
)
def test_a_mismatched_cell_tag_in_a_divergence_row_raises(row: str) -> None:
    with pytest.raises(ValueError, match="closes a"):
        live._html_divergence_entries(_divergence(row))


def test_cli_candidates_are_every_diff_line_and_must_be_divergences() -> None:
    assert live._cli_divergence_entries(
        "[UNSTABLE]\n  ! fixtures/hal_qnx.c:57  run1=0, run2=1\n"
    ) == ["  ! fixtures/hal_qnx.c:57  run1=0, run2=1"]

    for bad in (
        "  - fixtures/hal_qnx.c:39  expected 1, observed 0",
        "  ! fixtures/hal_qnx.c:57  run1=0, run2=1 trailing",
        "  ! fixtures/hal_qnx.c:57",
    ):
        with pytest.raises(AssertionError):
            live._cli_divergence_entries(bad)
