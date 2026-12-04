"""Behaviour tests for the ``cove`` CLI: plan, apply, undo, serve and exit codes."""

import errno
import json
import os
import shlex
import tempfile
import threading
import urllib.request
from pathlib import Path

import pytest

from cove.__main__ import _make_server, main
from cove.demo import load_demo_harvests
from cove.models import load_lockfile, sha256_file

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
LOCK = FIXTURES / "coverage.lock"


def _copy_lock(tmp_path: Path) -> Path:
    target = tmp_path / "coverage.lock"
    target.write_bytes(LOCK.read_bytes())
    return target


def test_plan_demo_seeded_drift_exits_one_and_writes_html(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    code = main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)])

    out = capsys.readouterr().out
    assert code == 1
    assert "[DRIFT]" in out
    assert "HTML report:" in out
    assert "DEMO MODE: CACHED QNX 8.0 FIXTURE" in html.read_text(encoding="utf-8")


def test_plan_demo_unstable_exits_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["plan", "--demo", "--demo-unstable", "--lock", str(LOCK)])

    assert code == 1
    assert "[UNSTABLE]" in capsys.readouterr().out


def _clean_fixture_tree(tmp_path: Path) -> Path:
    """A minimal one-file fixture bundle whose harvest hits every executable line."""
    root = tmp_path / "clean"
    fixtures = root / "fixtures"
    fixtures.mkdir(parents=True)
    source = fixtures / "hal_clean.c"
    source.write_text("int main(void)\n{\n    return 0;\n}\n", encoding="utf-8")
    digest = sha256_file(source)
    harvest = json.dumps(
        {
            "mode": "demo",
            "fixture_sha256": digest,
            "lines": {"fixtures/hal_clean.c": {"1": 1, "3": 1}},
        }
    )
    (fixtures / "harvest_run1.json").write_text(harvest, encoding="utf-8")
    (fixtures / "harvest_run2.json").write_text(harvest, encoding="utf-8")
    (fixtures / "coverage.lock").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "fixture_sha256": digest,
                "files": {
                    "fixtures/hal_clean.c": {
                        "qnx_only_lines": [],
                        "expected": {"1": 1, "3": 1},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return root


def test_plan_clean_fixture_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _clean_fixture_tree(tmp_path)
    monkeypatch.setattr("cove.__main__.ROOT", root)
    monkeypatch.setattr("cove.__main__.FIXTURES", root / "fixtures")

    code = main(["plan", "--demo", "--lock", str(root / "fixtures" / "coverage.lock")])

    assert code == 0
    assert "[PASS]" in capsys.readouterr().out


def test_plan_requires_demo_or_ifs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["plan", "--lock", str(LOCK), "--html", str(tmp_path / "r.html")])

    assert code == 2
    assert "--demo" in capsys.readouterr().err
    assert not (tmp_path / "r.html").exists()


def test_plan_ifs_before_runner_errors_two_instead_of_falling_back_to_demo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "live.html"

    code = main(
        ["plan", "--ifs", "build/cove-x86_64.ifs", "--lock", str(LOCK), "--html", str(html)]
    )

    err = capsys.readouterr().err
    assert code == 2
    assert "runner" in err.lower() or "T-006" in err
    assert "DEMO MODE" not in err
    assert not html.exists()


def test_plan_file_filter_narrows_the_diff(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    code = main(
        ["plan", "--demo", "--lock", str(LOCK), "--file", "fixtures/hal_qnx.c", "--html", str(html)]
    )

    assert code == 1
    assert "fixtures/hal_qnx.c:57" in capsys.readouterr().out


def test_plan_invalid_lockfile_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = tmp_path / "coverage.lock"
    lock.write_text(json.dumps({"schema_version": 99, "files": {}}), encoding="utf-8")

    code = main(["plan", "--demo", "--lock", str(lock)])

    assert code == 2
    assert "schema_version" in capsys.readouterr().err


def test_plan_missing_lockfile_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["plan", "--demo", "--lock", str(tmp_path / "absent.lock")])

    assert code == 2
    assert "absent.lock" in capsys.readouterr().err


def test_apply_demo_then_undo_restores_the_lockfile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)
    before = lock.read_bytes()

    assert main(["apply", "--demo", "--lock", str(lock)]) == 0
    changed = load_lockfile(lock)
    assert lock.with_name("coverage.lock.bak").exists()
    assert changed.fixture_sha256 == sha256_file(FIXTURES / "hal_qnx.c")
    assert changed != load_lockfile(Path(LOCK))

    assert main(["undo", "--lock", str(lock)]) == 0
    assert lock.read_bytes() == before
    capsys.readouterr()


def test_undo_without_a_backup_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)

    code = main(["undo", "--lock", str(lock)])

    assert code == 2
    assert "backup" in capsys.readouterr().err.lower()


def test_apply_ifs_before_runner_errors_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)

    code = main(["apply", "--ifs", "build/cove-x86_64.ifs", "--lock", str(lock)])

    assert code == 2
    assert "runner" in capsys.readouterr().err.lower() or "T-006" in capsys.readouterr().err


def test_apply_refuses_an_unstable_harvest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)
    before = lock.read_bytes()
    monkeypatch.setattr(
        "cove.__main__.load_demo_harvests",
        lambda fixtures, unstable=False: load_demo_harvests(fixtures, unstable=True),
    )

    code = main(["apply", "--demo", "--lock", str(lock)])

    # UNSTABLE is a coverage verdict (1), not a usage error (2).
    assert code == 1
    assert "UNSTABLE" in capsys.readouterr().err
    assert lock.read_bytes() == before
    assert not lock.with_name("coverage.lock.bak").exists()


def test_unknown_command_returns_two_instead_of_raising() -> None:
    assert main(["bogus"]) == 2


def test_help_returns_zero() -> None:
    assert main(["--help"]) == 0


def test_plan_rejects_html_that_would_overwrite_the_lockfile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)
    before = lock.read_bytes()

    code = main(["plan", "--demo", "--lock", str(lock), "--html", str(lock)])

    assert code == 2
    assert "lock" in capsys.readouterr().err.lower()
    assert lock.read_bytes() == before
    assert not lock.with_name("coverage.lock.bak").exists()


def test_plan_rejects_html_that_resolves_to_the_lockfile_via_dotdot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)
    before = lock.read_bytes()
    indirect = tmp_path / "nested" / ".." / "coverage.lock"

    code = main(["plan", "--demo", "--lock", str(lock), "--html", str(indirect)])

    assert code == 2
    assert capsys.readouterr().err
    assert lock.read_bytes() == before


def test_plan_writes_html_atomically_in_repo_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged: list[Path] = []
    real_mkstemp = tempfile.mkstemp

    def record(*args: object, **kwargs: object) -> tuple[int, str]:
        staged.append(Path(kwargs["dir"]))
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkstemp", record)

    html = tmp_path / "nested" / "report.html"
    assert main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)]) == 1

    # Staged under the repo's .scratch/, never beside the report or in /tmp.
    assert staged == [ROOT / ".scratch"]
    assert html.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert list(html.parent.glob(".*.tmp")) == []
    assert list((ROOT / ".scratch").glob(".*.tmp")) == []
    # mkstemp creates 0600; the report must keep ordinary umask permissions.
    assert html.stat().st_mode & 0o444 == 0o444


def test_plan_html_write_exdev_exits_two_without_leaving_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    def cross_device(src: object, dst: object, *args: object, **kwargs: object) -> None:
        raise OSError(errno.EXDEV, "cross-device link")

    monkeypatch.setattr(os, "replace", cross_device)

    code = main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)])

    assert code == 2
    assert "cross-device" in capsys.readouterr().err
    assert not html.exists()
    assert list((ROOT / ".scratch").glob(".*.tmp")) == []


def test_plan_unresolvable_path_exits_two_instead_of_leaking_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    def loop(self: Path, *args: object, **kwargs: object) -> Path:
        raise OSError(errno.ELOOP, "too many levels of symbolic links")

    monkeypatch.setattr(Path, "resolve", loop)

    code = main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)])

    captured = capsys.readouterr()
    assert code == 2
    assert "symbolic links" in captured.err
    assert captured.out == ""
    assert not html.exists()


def test_plan_repro_command_replays_the_effective_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"
    argv = [
        "plan",
        "--demo",
        "--demo-unstable",
        "--file",
        "fixtures/hal qnx.c",
        "--lock",
        str(LOCK),
        "--html",
        str(html),
    ]

    assert main(argv) == 1
    out = capsys.readouterr().out
    repro = next(line.split("repro: ", 1)[1] for line in out.splitlines() if "repro: " in line)

    assert repro.startswith("python3 -m cove ")
    assert shlex.split(repro) == ["python3", "-m", "cove", *argv]
    # Spaces are quoted, so replaying the line yields the same tokens.
    assert "'fixtures/hal qnx.c'" in repro


def test_plan_repro_of_an_unstable_run_replays_unstable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["plan", "--demo", "--demo-unstable", "--lock", str(LOCK)]) == 1
    out = capsys.readouterr().out
    repro = next(line.split("repro: ", 1)[1] for line in out.splitlines() if "repro: " in line)

    assert "--demo-unstable" in shlex.split(repro)
    assert "[UNSTABLE]" in out


def test_plan_repro_fills_in_a_defaulted_lock_and_html(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    html = ROOT / ".scratch" / "defaulted.html"
    monkeypatch.setattr("sys.argv", ["cove", "plan", "--demo", "--html", str(html)])

    assert main() == 1
    out = capsys.readouterr().out
    repro = next(line.split("repro: ", 1)[1] for line in out.splitlines() if "repro: " in line)

    assert shlex.split(repro) == [
        "python3", "-m", "cove", "plan", "--demo", "--html", str(html),
        "--lock", str(LOCK),
    ]


def test_plan_write_failure_announces_no_success_or_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)

    code = main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)])

    captured = capsys.readouterr()
    assert code == 2
    assert "disk full" in captured.err
    assert captured.out == ""


def test_html_write_failure_leaves_no_partial_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "report.html"

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)

    code = main(["plan", "--demo", "--lock", str(LOCK), "--html", str(html)])

    assert code == 2
    assert "disk full" in capsys.readouterr().err
    assert not html.exists()
    assert list(tmp_path.glob(".*.tmp")) == []


def test_serve_binds_loopback_and_serves_the_requested_dir(tmp_path: Path) -> None:
    (tmp_path / "report.html").write_text("served", encoding="utf-8")
    server = _make_server(tmp_path, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        assert host == "127.0.0.1"
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/report.html") as response:
            assert response.read() == b"served"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
