"""Static checks for the target-side collector hook contracts.

The hooks link into a QNX binary, so there is no host-side unit harness; these
assertions pin the two ordering rules the T-005 integration boot depends on.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "qnx_agent" / "collector_hooks.c").read_text(encoding="utf-8")


def _function_body(name: str) -> str:
    """The body braces of the first ``<name>(...)`` definition in the source."""
    match = re.search(rf"\b{name}\s*\([^)]*\)\s*\{{", SOURCE)
    assert match is not None, f"{name} is not defined"
    start = match.end() - 1
    depth = 0
    for index in range(start, len(SOURCE)):
        if SOURCE[index] == "{":
            depth += 1
        elif SOURCE[index] == "}":
            depth -= 1
            if depth == 0:
                return SOURCE[start : index + 1]
    raise AssertionError(f"unbalanced braces in {name}")


def test_destructor_connects_before_the_pathname_selftest() -> None:
    body = _function_body("cove_autoflush")

    connect = body.index("coid = cove_connect(")
    selftest = body.index("path_rc = cove_selftest_pathname(")

    assert connect < selftest, (
        "cove_connect() must run first so /dev/coverage is registered before "
        "cove_selftest_pathname() can report rc=0"
    )
    # The connection is still released on the explicit-flush path.
    assert "ConnectDetach(coid)" in body


def test_both_collectors_mark_the_frame_as_owned() -> None:
    for name in ("cove_collect_gcov", "cove_collect_pc"):
        body = _function_body(name)
        assert "g_collect_done = 1" in body, (
            f"{name} must set g_collect_done so the destructor never adds a "
            "second frame"
        )


def test_explicit_pc_harvest_cannot_trigger_a_destructor_gcov_flush() -> None:
    body = _function_body("cove_collect_pc")

    guard = body.index("g_collect_done = 1")
    first_send = min(
        index
        for index in (
            body.find("cove_send_pc("),
            body.find("send_record("),
        )
        if index != -1
    )

    assert guard < first_send, "the guard must be set before any record is sent"
