"""Behaviour tests for the ``cove`` CLI: plan, apply, undo, serve and exit codes."""

import errno
import html as html_module
import json
import os
import re
import shlex
import tempfile
import threading
import urllib.request
from pathlib import Path

import pytest

from cove.__main__ import _make_server, _parser, main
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


def test_plan_ifs_without_an_image_exits_two_instead_of_falling_back_to_demo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    html = tmp_path / "live.html"

    code = main(
        ["plan", "--ifs", str(tmp_path / "absent.ifs"), "--lock", str(LOCK), "--html", str(html)]
    )

    err = capsys.readouterr().err
    assert code == 2
    assert "ifs" in err.lower()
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


def test_apply_ifs_without_an_image_errors_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lock = _copy_lock(tmp_path)

    code = main(["apply", "--ifs", str(tmp_path / "absent.ifs"), "--lock", str(lock)])

    assert code == 2
    assert "ifs" in capsys.readouterr().err.lower()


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


def test_unknown_command_returns_two_instead_of_raising() -> None:    assert main(["bogus"]) == 2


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


# ---- live --ifs mode --------------------------------------------------


def _fake_frame(seq: int = 1, mode: str = "gcov"):
    from cove.framing import FramePayload

    return FramePayload(
        version=1,
        mode=mode,
        seq=seq,
        payload=b"adcg-payload",
        crc32_hex="0" * 8,
    )


def _ifs(tmp_path: Path, *, notes: bool = True) -> Path:
    """An IFS with the .gcno notes the shipped gcov collector needs."""
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    if notes:
        ifs.with_suffix(".gcno").write_bytes(b"notes")
    return ifs


def _patch_live(
    monkeypatch: pytest.MonkeyPatch, *, run2_extra: bool = False, fail: bool = False
) -> dict[str, list[object]]:
    """Stand in for QEMU + addr2line, keeping the CLI's reconcile path real."""
    from cove.models import Harvest
    from cove.runner import RunnerError

    calls: dict[str, list[object]] = {"harvest": [], "symbolize": []}

    def fake_harvest(ifs_path: object, **kwargs: object) -> object:
        calls["harvest"].append((ifs_path, kwargs))
        if fail:
            raise RunnerError(
                "ERR_QEMU_TIMEOUT", "no frame within 15s", ("boot-line-1", "boot-line-2")
            )
        return _fake_frame(seq=len(calls["harvest"]))

    def fake_symbolize(frame: object, **kwargs: object) -> Harvest:
        calls["symbolize"].append((frame, kwargs))
        lines = {"fixtures/hal_qnx.c": {39: 1, 55: 1}}
        if run2_extra and getattr(frame, "seq", 0) == 2:
            lines["fixtures/hal_qnx.c"][55] = 2
        return Harvest(mode="gcov", fixture_sha256="f" * 64, lines=lines)

    monkeypatch.setattr("cove.__main__.run_qemu_harvest", fake_harvest)
    monkeypatch.setattr("cove.__main__.symbolize_frame", fake_symbolize)
    return calls


def test_plan_ifs_runs_a_dual_harvest_and_exits_one_on_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"
    calls = _patch_live(monkeypatch)

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html)])

    out = capsys.readouterr().out
    assert code == 1
    assert "[DRIFT]" in out
    assert "DEMO MODE" not in out
    assert len(calls["harvest"]) == 2, "live mode needs two consecutive harvests"
    assert len(calls["symbolize"]) == 2
    assert html.exists()
    report = html.read_text(encoding="utf-8")
    # The demo banner exists but must stay hidden in a live report.
    assert re.search(r'<div id="demo-banner"[^>]* hidden>', report)
    assert "--demo" not in shlex.split(_commands(report, "cmd-repro"))


def test_plan_ifs_reports_unstable_when_the_two_runs_disagree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    _patch_live(monkeypatch, run2_extra=True)

    code = main(
        ["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(tmp_path / "r.html")]
    )

    assert code == 1
    assert "[UNSTABLE]" in capsys.readouterr().out


def test_plan_ifs_runner_error_exits_two_with_the_tail_and_no_demo_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"
    _patch_live(monkeypatch, fail=True)

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html)])

    captured = capsys.readouterr()
    assert code == 2
    assert "ERR_QEMU_TIMEOUT" in captured.err
    assert "boot-line-2" in captured.err
    assert "DEMO MODE" not in captured.out
    assert "[DRIFT]" not in captured.out
    assert not html.exists()


def test_apply_ifs_runner_error_exits_two_and_leaves_the_lock_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    lock = _copy_lock(tmp_path)
    before = lock.read_bytes()
    _patch_live(monkeypatch, fail=True)

    code = main(["apply", "--ifs", str(ifs), "--lock", str(lock)])

    captured = capsys.readouterr()
    assert code == 2
    assert "ERR_QEMU_TIMEOUT" in captured.err
    # The retry must replay the failing subcommand, not a plan under its name.
    retry = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove")
    )
    retry_args = shlex.split(retry)
    assert retry_args[3] == "apply"
    # apply has no --html, so neither the retry nor the demo hint may invent one.
    assert not any(token.startswith("--html") for token in retry_args)
    demo = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove apply --demo")
    )
    assert f"--lock={lock}" in shlex.split(demo)
    assert lock.read_bytes() == before
    assert not lock.with_name("coverage.lock.bak").exists()


def test_apply_ifs_promotes_a_stable_live_harvest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    lock = _copy_lock(tmp_path)
    _patch_live(monkeypatch)

    code = main(["apply", "--ifs", str(ifs), "--lock", str(lock)])

    assert code == 0
    assert "Applied dual harvest" in capsys.readouterr().out
    assert load_lockfile(lock).files["fixtures/hal_qnx.c"].expected == {39: 1, 55: 1}
    assert lock.with_name("coverage.lock.bak").exists()


def test_live_mode_threads_transport_timeout_and_debug_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    calls = _patch_live(monkeypatch)

    main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK),
            "--html", str(tmp_path / "r.html"),
            "--transport", "tcp", "--timeout", "3", "--debug-serial",
        ]
    )

    assert calls["harvest"], "no harvest attempted"
    for _, kwargs in calls["harvest"]:
        assert kwargs["transport"] == "tcp"
        assert kwargs["timeout"] == 3
        assert kwargs["debug_serial"] is True


def test_apply_accepts_transport_timeout_and_debug_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = _ifs(tmp_path)
    calls = _patch_live(monkeypatch)

    main(
        [
            "apply", "--ifs", str(ifs), "--lock", str(_copy_lock(tmp_path)),
            "--transport", "ser1", "--timeout", "9", "--debug-serial",
        ]
    )

    assert calls["harvest"]
    for _, kwargs in calls["harvest"]:
        assert kwargs["transport"] == "ser1"
        assert kwargs["timeout"] == 9
        assert kwargs["debug_serial"] is True


def test_live_symbolizer_missing_gcno_exits_two_without_a_demo_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import cove.__main__ as cli

    ifs = _ifs(tmp_path, notes=False)  # no cove.gcno beside it
    monkeypatch.setattr(cli, "run_qemu_harvest", lambda *a, **k: _fake_frame())

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK),
            "--html", str(tmp_path / "r.html"),
        ]
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "gcno" in captured.err.lower()
    assert "DEMO MODE" not in captured.out
    assert captured.out == ""


def test_plan_rejects_html_that_would_overwrite_the_ifs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    before = ifs.read_bytes()

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(ifs)])

    assert code == 2
    assert "ifs" in capsys.readouterr().err.lower()
    assert ifs.read_bytes() == before


def test_plan_rejects_html_that_would_overwrite_a_companion_gcno(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    gcno = ifs.with_suffix(".gcno")
    before = gcno.read_bytes()

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(gcno)])

    assert code == 2
    err = capsys.readouterr().err.lower()
    assert ".gcno" in err or "--ifs" in err
    assert gcno.read_bytes() == before


def test_plan_rejects_html_that_would_overwrite_the_companion_elf(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    elf = ifs.parent / "hal_qnx.elf"
    elf.write_bytes(b"\x7fELF")
    before = elf.read_bytes()

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(elf)])

    assert code == 2
    assert ".elf" in capsys.readouterr().err.lower()
    assert elf.read_bytes() == before


def test_plan_rejects_a_companion_path_reached_through_dotdot(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    indirect = tmp_path / "nested" / ".." / ifs.with_suffix(".gcno").name
    (tmp_path / "nested").mkdir()
    before = ifs.with_suffix(".gcno").read_bytes()

    code = main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(indirect)])

    assert code == 2
    assert ifs.with_suffix(".gcno").read_bytes() == before


def test_plan_and_apply_reject_if_and_demo_together(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)

    assert main(["plan", "--ifs", str(ifs), "--demo", "--lock", str(LOCK)]) == 2
    assert main(["apply", "--ifs", str(ifs), "--demo", "--lock", str(_copy_lock(tmp_path))]) == 2

    err = capsys.readouterr().err
    assert "mutually exclusive" in err
    assert not (tmp_path / "r.html").exists()
    assert not (tmp_path / "coverage.lock.bak").exists()


def test_timeout_prints_a_copyable_debug_serial_retry_and_a_separate_demo_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"
    _patch_live(monkeypatch, fail=True)

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html),
            "--transport", "tcp", "--timeout", "7",
        ]
    )

    assert code == 2
    captured = capsys.readouterr()
    assert "ERR_QEMU_TIMEOUT" in captured.err
    retry = next(
        line.strip() for line in captured.err.splitlines() if line.strip().startswith("python3 -m cove")
    )
    assert shlex.split(retry) == [
        "python3", "-m", "cove", "plan", f"--ifs={ifs}", f"--lock={LOCK}",
        f"--html={html}", "--transport=tcp", "--timeout=7", "--debug-serial",
    ]
    # The fixture hint is a separate, explicit command, never a silent fallback.
    demo = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove plan --demo")
    )
    demo_args = shlex.split(demo)
    assert "--demo" in demo_args
    # The disclosed run lands in the same lock + report, so it is comparable.
    assert f"--lock={LOCK}" in demo_args
    assert f"--html={html}" in demo_args
    assert "DEMO MODE" not in captured.out
    assert not html.exists()


def test_frame_corrupt_prints_a_copyable_retry_from_the_effective_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from cove.runner import RunnerError

    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"

    def corrupt(*args: object, **kwargs: object) -> object:
        raise RunnerError("ERR_FRAME_CORRUPT", "CRC32 mismatch: deadbeef", ("line",))

    monkeypatch.setattr("cove.__main__.run_qemu_harvest", corrupt)

    code = main(
        ["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html), "--timeout", "9"]
    )

    assert code == 2
    captured = capsys.readouterr()
    assert "ERR_FRAME_CORRUPT" in captured.err
    retry = next(
        line.strip() for line in captured.err.splitlines() if line.strip().startswith("python3 -m cove")
    )
    assert shlex.split(retry) == [
        "python3", "-m", "cove", "plan", f"--ifs={ifs}", f"--lock={LOCK}",
        f"--html={html}", "--transport=ser1", "--timeout=9",
    ]
    assert "--debug-serial" not in retry
    assert "--demo" not in retry


def test_frame_corrupt_retry_keeps_the_callers_debug_serial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from cove.runner import RunnerError

    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"

    def corrupt(*args: object, **kwargs: object) -> object:
        raise RunnerError("ERR_FRAME_CORRUPT", "CRC32 mismatch: deadbeef", ("line",))

    monkeypatch.setattr("cove.__main__.run_qemu_harvest", corrupt)

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html),
            "--debug-serial", "--transport", "tcp", "--timeout", "5",
        ]
    )

    assert code == 2
    captured = capsys.readouterr()
    retry = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove")
    )
    # The corrupt retry replays the same run: the caller's echo stays on.
    retry_args = shlex.split(retry)
    assert "--debug-serial" in retry_args
    assert "--transport=tcp" in retry_args
    assert "--timeout=5" in retry_args


def test_timeout_retry_forces_debug_serial_even_when_not_requested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = _ifs(tmp_path)
    _patch_live(monkeypatch, fail=True)

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK),
            "--html", str(tmp_path / "r.html"),
        ]
    )

    assert code == 2
    captured = capsys.readouterr()
    retry = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove")
    )
    # A timeout's whole diagnostic is the echoed serial, so it is forced on.
    assert "--debug-serial" in shlex.split(retry)


def test_tcp_timeout_prints_the_same_forced_debug_serial_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from cove.runner import RunnerError

    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"

    def tcp_timeout(*args: object, **kwargs: object) -> object:
        raise RunnerError(
            "ERR_TCP_TRANSPORT",
            "tcp harvest on 127.0.0.1:5005 received no frame within 4s",
            ("boot-line-1",),
            timed_out=True,
        )

    monkeypatch.setattr("cove.__main__.run_qemu_harvest", tcp_timeout)

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html),
            "--transport", "tcp", "--timeout", "4",
        ]
    )

    assert code == 2
    captured = capsys.readouterr()
    # The transport code stays truthful...
    assert "ERR_TCP_TRANSPORT" in captured.err
    # ...while the retry is the serial-timeout retry: --debug-serial forced on.
    retry = next(
        line.strip() for line in captured.err.splitlines() if line.strip().startswith("python3 -m cove")
    )
    assert shlex.split(retry) == [
        "python3", "-m", "cove", "plan", f"--ifs={ifs}", f"--lock={LOCK}",
        f"--html={html}", "--transport=tcp", "--timeout=4", "--debug-serial",
    ]
    demo = next(
        line.strip()
        for line in captured.err.splitlines()
        if line.strip().startswith("python3 -m cove plan --demo")
    )
    assert f"--lock={LOCK}" in shlex.split(demo)
    assert not html.exists()


def test_serial_timeout_prints_the_same_forced_debug_serial_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from cove.runner import RunnerError

    ifs = _ifs(tmp_path)

    def serial_timeout(*args: object, **kwargs: object) -> object:
        raise RunnerError("ERR_QEMU_TIMEOUT", "no frame within 4s", ("line",), timed_out=True)

    monkeypatch.setattr("cove.__main__.run_qemu_harvest", serial_timeout)

    code = main(
        [
            "plan", "--ifs", str(ifs), "--lock", str(LOCK),
            "--html", str(tmp_path / "r.html"), "--timeout", "4",
        ]
    )

    assert code == 2
    err = capsys.readouterr().err
    retry = next(
        line.strip() for line in err.splitlines() if line.strip().startswith("python3 -m cove")
    )
    assert "--debug-serial" in shlex.split(retry)
    assert "--timeout=4" in shlex.split(retry)


def _commands(text: str, element_id: str) -> str:
    match = re.search(rf'<code id="{element_id}" class="cmd">(.*?)</code>', text)
    assert match is not None, f"missing {element_id}"
    return html_module.unescape(match.group(1))


def test_generated_report_commands_replay_through_the_cli_parser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Drive a full live CLI invocation so the report's cmd-repro comes from the
    # real _repro_command(), not a hand-written stand-in. No --transport and no
    # --timeout are passed: their effective defaults must still be replayed.
    ifs = _ifs(tmp_path)
    html = tmp_path / "report.html"
    _patch_live(monkeypatch)

    assert main(["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(html)]) == 1
    text = html.read_text(encoding="utf-8")

    parser = _parser()
    ids = re.findall(r'<code id="(cmd-[^"]+)" class="cmd">', text)
    assert {"cmd-repro", "cmd-apply", "cmd-demo-replay", "cmd-inspector"} <= set(ids), ids
    assert any(element_id.startswith("cmd-file-") for element_id in ids), ids
    for element_id in ids:
        command = _commands(text, element_id)
        if element_id == "cmd-undo":
            continue  # undo replays no live knobs
        flags = shlex.split(command)
        tokens = flags[3:] if flags[:3] == ["python3", "-m", "cove"] else flags[1:]
        args = parser.parse_args(tokens)
        if element_id == "cmd-demo-replay":
            assert args.command == "plan" and args.demo and args.ifs is None
            assert args.lock == "fixtures/coverage.lock"
            continue
        # Presence matters: an omitted flag still parses to the same defaults, so
        # only these two assertions catch a replay that silently dropped a knob.
        # cmd-repro is space-separated, the generated commands use `=`.
        assert any(token.startswith("--transport") for token in flags), (
            element_id,
            command,
        )
        assert any(token.startswith("--timeout") for token in flags), (
            element_id,
            command,
        )
        assert args.ifs == str(ifs), (element_id, command)
        assert args.transport == "ser1", (element_id, command)
        assert args.timeout == 15, (element_id, command)
        assert args.debug_serial is False
        assert not getattr(args, "demo", False)
    for element_id in (i for i in ids if i.startswith("cmd-file-")):
        parsed = shlex.split(_commands(text, element_id))
        assert parsed[1] == "plan" and any(t.startswith("--file=") for t in parsed)


# ---- a symlinked .scratch/ is a staging rejection, not a traceback ----


def _symlinked_scratch_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".scratch").symlink_to(outside, target_is_directory=True)
    return repo


def test_demo_plan_rejects_a_symlinked_scratch_with_exit_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _symlinked_scratch_repo(tmp_path)

    code = main(
        ["plan", "--demo", "--lock", str(LOCK), "--html", str(repo / "report.html")]
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "symlink" in captured.err
    assert "Traceback" not in captured.err
    assert not (repo / "report.html").exists()


def test_live_plan_rejects_a_symlinked_scratch_with_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _symlinked_scratch_repo(tmp_path)
    ifs = _ifs(tmp_path)
    _patch_live(monkeypatch)

    code = main(
        ["plan", "--ifs", str(ifs), "--lock", str(LOCK), "--html", str(repo / "r.html")]
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "symlink" in captured.err
    assert "Traceback" not in captured.err
    assert not (repo / "r.html").exists()


def test_undo_rejects_a_symlinked_scratch_with_exit_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _symlinked_scratch_repo(tmp_path)
    lock = _copy_lock(repo)
    lock.with_name("coverage.lock.bak").write_bytes(LOCK.read_bytes())
    before = lock.read_bytes()

    code = main(["undo", "--lock", str(lock)])

    captured = capsys.readouterr()
    assert code == 2
    assert "symlink" in captured.err
    assert "Traceback" not in captured.err
    assert lock.read_bytes() == before
