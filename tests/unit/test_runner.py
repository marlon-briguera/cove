"""Behaviour tests for the ephemeral QEMU boot harness."""

from __future__ import annotations

import base64
import errno
import inspect
import json
import os
import socket
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest

from cove import runner
from cove.framing import FramePayload
from cove.runner import (
    ERR_FRAME_CORRUPT,
    ERR_QEMU_TIMEOUT,
    ERR_TCP_TRANSPORT,
    RunnerError,
    run_qemu_harvest,
)

_PRELUDE = (
    "#!/usr/bin/env python3\n"
    "import json, os, sys, time\n"
    "from pathlib import Path\n"
    "H = Path(__file__).resolve().parent\n"
    "(H / 'argv.json').write_text(json.dumps(sys.argv[1:]))\n"
    "(H / 'pid').write_text(str(os.getpid()))\n"
)


def _fake_qemu(tmp_path: Path, body: str) -> Path:
    """A stand-in ``qemu-system-x86_64`` that records its argv and runs ``body``."""
    script = tmp_path / "fake-qemu"
    script.write_text(_PRELUDE + body, encoding="utf-8")
    script.chmod(0o755)
    return script


def _write_serial(tmp_path: Path, text: str) -> Path:
    """Body that prints ``text`` and exits, the way a booting guest would."""
    data = tmp_path / "serial.txt"
    data.write_text(text, encoding="utf-8")
    return _fake_qemu(
        tmp_path,
        f"sys.stdout.write((H / 'serial.txt').read_text())\n"
        "sys.stdout.flush()\n",
    )


def _frame(
    payload: bytes = b"adcg-payload", *, mode: str = "gcov", seq: int = 1, crc: str | None = None
) -> str:
    encoded = base64.b64encode(payload).decode("ascii")
    checksum = crc if crc is not None else f"{zlib.crc32(payload):08x}"
    return (
        "@@COVE_START@@\n"
        "VERSION=1\n"
        f"MODE={mode}\n"
        f"SEQ={seq}\n"
        f"PAYLOAD_BASE64={encoded}\n"
        f"CRC32={checksum}\n"
        "@@COVE_END@@\n"
    )


def _require_free_guest_port() -> None:
    """Skip when another process owns the port the guest dials.

    socket.create_server (used by the runner) sets SO_REUSEADDR, so the probe
    must too, or a TIME_WAIT socket would be misread as a busy port.
    """
    try:
        probe = socket.create_server(("127.0.0.1", runner.GUEST_TCP_PORT))
    except OSError:
        pytest.skip(f"port {runner.GUEST_TCP_PORT} is already in use")
    probe.close()


def _boot_log(n: int = 5) -> str:
    return "".join(f"boot-line-{line}\n" for line in range(1, n + 1))


def test_returns_the_verified_frame(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(
        tmp_path, _boot_log() + _frame(b"adcg-data", seq=2) + "tail\n"
    )

    frame = run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert frame == FramePayload(
        version=1,
        mode="gcov",
        seq=2,
        payload=b"adcg-data",
        crc32_hex=f"{zlib.crc32(b'adcg-data'):08x}",
    )


def test_argv_is_an_explicit_list_and_shell_is_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "with space" / "cove x86.ifs"
    ifs.parent.mkdir()
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _frame())

    seen: dict[str, object] = {}
    real_popen = subprocess.Popen

    def spy(argv: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["argv"] = argv
        seen["shell"] = kwargs.get("shell")
        return real_popen(argv, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    argv = seen["argv"]
    assert isinstance(argv, list), "argv must be a list, never a shell string"
    assert seen["shell"] is False
    assert argv[0] == str(qemu)
    assert argv[1:] == [
        "-cpu", "max",
        "-m", "256",
        "-nographic",
        "-no-reboot",
        "-kernel", str(ifs),
    ], "the path with spaces must survive as one argv element"
    assert json.loads((tmp_path / "argv.json").read_text()) == argv[1:]


def test_timeout_terminates_the_child_and_keeps_the_tail(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _fake_qemu(
        tmp_path,
        "sys.stdout.write('hung guest\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=0.3)

    error = excinfo.value
    assert error.code == ERR_QEMU_TIMEOUT
    assert error.tail_lines == ("hung guest",)

    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_corrupt_frame_reports_frame_corrupt_with_the_last_15_lines(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    noise = "".join(f"noise-{line}\n" for line in range(1, 41))
    qemu = _write_serial(tmp_path, noise + _frame(crc="deadbeef"))

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    error = excinfo.value
    assert error.code == ERR_FRAME_CORRUPT
    assert len(error.tail_lines) == 15
    assert error.tail_lines == tuple((noise + _frame(crc="deadbeef")).splitlines()[-15:])


def test_tcp_failure_is_reported_and_never_falls_back_to_serial(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # The guest dials a fixed port, so the host must own it; skip a busy port.
    _require_free_guest_port()
    # A TCP-mode guest prints the connect failure and emits no serial frame.
    qemu = _write_serial(
        tmp_path,
        "coverage_resmgr: /dev/coverage transport=tcp\n"
        "coverage_resmgr: tcp connect 10.0.2.2:5005 failed\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.4)

    error = excinfo.value
    assert error.code == ERR_TCP_TRANSPORT
    assert "tcp" in error.message.lower()
    assert any("tcp connect" in line for line in error.tail_lines)


def test_tcp_harvest_accepts_a_frame_from_the_guest(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()

    frame = _frame(b"adcg-over-tcp", seq=3)
    data = tmp_path / "frame.txt"
    data.write_text(frame, encoding="utf-8")
    # The guest dials 10.0.2.2:5005, which slirp maps to host loopback.
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        f"s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    assert result.payload == b"adcg-over-tcp"
    assert result.seq == 3


def test_debug_serial_echoes_the_boot_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _boot_log(3) + _frame())

    run_qemu_harvest(ifs, qemu=qemu, timeout=5, debug_serial=True)

    assert "boot-line-3" in capsys.readouterr().err


def test_missing_ifs_or_qemu_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="IFS"):
        run_qemu_harvest(tmp_path / "absent.ifs", qemu="/bin/true", timeout=1)

    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    with pytest.raises(ValueError, match="qemu-system-x86_64"):
        run_qemu_harvest(ifs, qemu=None, timeout=1, search_path="")


def test_unknown_transport_is_rejected(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")

    with pytest.raises(ValueError, match="transport"):
        run_qemu_harvest(ifs, qemu="/bin/true", transport="carrier-pigeon", timeout=1)


def test_default_timeout_is_15_seconds() -> None:
    assert runner.DEFAULT_TIMEOUT_S == 15.0

    signature = inspect.signature(run_qemu_harvest)
    assert signature.parameters["timeout"].default == runner.DEFAULT_TIMEOUT_S


def test_child_runs_with_scratch_as_cwd_never_the_host_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "repo"
    (target / ".git").mkdir(parents=True)
    ifs = target / "build" / "cove.ifs"
    ifs.parent.mkdir()
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _frame())

    seen: dict[str, object] = {}
    real_popen = subprocess.Popen

    def spy(argv: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["cwd"] = kwargs.get("cwd")
        return real_popen(argv, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    cwd = Path(str(seen["cwd"]))
    assert cwd.is_relative_to(target / ".scratch"), f"{cwd} is not under .scratch/"


def test_timeout_reaps_a_child_that_ignores_sigterm(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _fake_qemu(
        tmp_path,
        "import signal\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "sys.stdout.write('stubborn guest\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=0.3)
    elapsed = time.monotonic() - started

    assert excinfo.value.code == ERR_QEMU_TIMEOUT
    # Boot and shutdown share one absolute deadline: 0.3s, then an immediate
    # SIGKILL and reap. No fresh grace may extend it.
    assert elapsed <= 0.8, f"shutdown overran the deadline by {elapsed:.1f}s"
    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_selector_registration_failure_still_reaps_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _fake_qemu(
        tmp_path,
        "sys.stdout.write('boot\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    class _BoomSelector:
        def __init__(self) -> None:
            self.closed = False

        def register(self, *args: object) -> None:
            raise RuntimeError("selector registration failed")

        def select(self, *args: object) -> list[object]:
            raise AssertionError("select must not run after a failed registration")

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(runner.selectors, "DefaultSelector", _BoomSelector)

    seen: dict[str, subprocess.Popen[bytes]] = {}
    real_popen = subprocess.Popen

    def spy(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["proc"] = real_popen(*args, **kwargs)  # type: ignore[arg-type]
        return seen["proc"]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    with pytest.raises(RuntimeError, match="registration failed"):
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    # The child was alive when registration failed, and must be reaped anyway.
    assert seen["proc"].poll() is not None
    # Its serial pipe must be closed too, not leaked with the dead child.
    assert seen["proc"].stdout is not None and seen["proc"].stdout.closed


def test_teardown_selector_failure_still_closes_the_serial_pipe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # A complete frame, so the harvest succeeds and its teardown drain runs.
    qemu = _write_serial(tmp_path, _frame(b"teardown-emfile"))

    real_selector = runner.selectors.DefaultSelector
    calls = {"count": 0}

    def factory(*args: object, **kwargs: object) -> object:
        calls["count"] += 1
        if calls["count"] > 1:  # acquisition succeeded; teardown cannot build one
            raise OSError(errno.EMFILE, "Too many open files")
        return real_selector(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.selectors, "DefaultSelector", factory)

    seen: dict[str, subprocess.Popen[bytes]] = {}
    real_popen = subprocess.Popen

    def spy(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["proc"] = real_popen(*args, **kwargs)  # type: ignore[arg-type]
        return seen["proc"]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    with pytest.raises(OSError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert excinfo.value.errno == errno.EMFILE
    assert seen["proc"].returncode is not None
    assert seen["proc"].stdout is not None and seen["proc"].stdout.closed


def test_tcp_listener_is_closed_when_the_spawn_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()

    def boom(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        raise OSError("cannot exec qemu")

    monkeypatch.setattr(runner, "_spawn", boom)

    with pytest.raises(OSError, match="cannot exec"):
        run_qemu_harvest(ifs, qemu="/bin/true", transport="tcp", timeout=1)

    # The port must be free again: a leaked listener would keep it bound.
    probe = socket.create_server(("127.0.0.1", runner.GUEST_TCP_PORT))
    probe.close()


def test_boot_noise_containing_the_end_token_does_not_end_the_frame(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # A marker embedded in boot text is not a complete marker line.
    noise = "kernel: embedded @@COVE_END@@ token\n"
    qemu = _write_serial(tmp_path, noise + _frame(b"real-frame", seq=4))

    frame = run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert frame.payload == b"real-frame"
    assert frame.seq == 4


def test_eof_before_a_complete_frame_is_corrupt_not_a_timeout(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    partial = "@@COVE_START@@\nVERSION=1\nMODE=gcov\n"
    qemu = _write_serial(tmp_path, partial)

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert excinfo.value.code == ERR_FRAME_CORRUPT


def test_eof_before_the_deadline_stays_corrupt_even_if_shutdown_is_slow(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # The guest closes the wire early but ignores SIGTERM, so shutdown runs past
    # the deadline; that slow shutdown must not relabel the early EOF a timeout.
    qemu = _fake_qemu(
        tmp_path,
        "import signal\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "sys.stdout.write('@@COVE_START@@\\nVERSION=1\\nMODE=gcov\\n')\n"
        "sys.stdout.flush()\n"
        # stderr is a dup of the same pipe, so both must close for a real EOF.
        "os.close(1)\n"
        "os.close(2)\n"
        "time.sleep(60)\n",
    )

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=1)

    assert excinfo.value.code == ERR_FRAME_CORRUPT
    assert time.monotonic() - started < 5


def test_tcp_connection_stalled_mid_frame_is_a_transport_error(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall(b'@@COVE_START@@\\nVERSION=1\\n')\n"
        "time.sleep(5)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.5)

    assert excinfo.value.code == ERR_TCP_TRANSPORT


def test_tcp_debug_serial_echoes_serial_not_the_tcp_payload(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    (tmp_path / "frame.txt").write_text(_frame(b"secret-tcp-payload"), encoding="utf-8")
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "sys.stdout.write('boot-line-serial\\n')\n"
        "sys.stdout.flush()\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6, debug_serial=True)

    err = capsys.readouterr().err
    assert "boot-line-serial" in err
    assert "@@COVE_START@@" not in err, "TCP payload must not be echoed as serial"


def test_tcp_drains_serial_concurrently_so_a_full_pipe_cannot_stall_the_guest(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    (tmp_path / "frame.txt").write_text(_frame(b"after-drain"), encoding="utf-8")
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        # Larger than a pipe buffer: an unread serial pipe would block here and
        # the guest would never reach its TCP connect.
        "sys.stdout.write('x' * 200000)\n"
        "sys.stdout.flush()\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=8)

    assert result.payload == b"after-drain"


def test_tcp_expired_deadline_is_a_transport_error_not_a_frame_error(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _write_serial(tmp_path, "no frame at all\n")

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.4)

    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert "within 0.4s" in excinfo.value.message
    # Expired deadline: no fresh grace past expiry.
    assert time.monotonic() - started <= 1.0, "an expired deadline must kill promptly"


def test_tcp_expiry_does_not_wait_for_a_grandchild_holding_the_pipe(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    # The guest never connects, ignores SIGTERM, and leaves a grandchild on
    # stdout; draining that pipe after expiry must not add any wait budget.
    qemu = _fake_qemu(
        tmp_path,
        "import signal, subprocess, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "subprocess.Popen(['sleep', '30'])\n"
        "sys.stdout.write('pipe-hog\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(30)\n",
    )

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.6)
    elapsed = time.monotonic() - started

    assert excinfo.value.code == ERR_TCP_TRANSPORT
    # Buffered bytes are drained with a zero wait: budget + kill + reap only.
    assert elapsed < 0.6 + 0.15, f"drain past expiry added {elapsed - 0.6:.2f}s"


def test_tcp_partial_setup_failure_closes_the_listener_pipe_and_reaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()

    class _BoomReader:
        def __init__(self, fd: int) -> None:
            raise RuntimeError("serial reader setup failed")

    monkeypatch.setattr(runner, "_SerialReader", _BoomReader)

    seen: dict[str, subprocess.Popen[bytes]] = {}
    real_popen = subprocess.Popen

    def spy(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["proc"] = real_popen(*args, **kwargs)  # type: ignore[arg-type]
        return seen["proc"]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    with pytest.raises(RuntimeError, match="reader setup failed"):
        run_qemu_harvest(ifs, qemu="/bin/true", transport="tcp", timeout=1)

    # The child existed when setup failed: it must be reaped, its pipe closed,
    # and the listener released so another boot can own the port.
    assert seen["proc"].poll() is not None
    assert seen["proc"].stdout is not None and seen["proc"].stdout.closed
    probe = socket.create_server(("127.0.0.1", runner.GUEST_TCP_PORT))
    probe.close()


def test_serial_accepts_an_unterminated_final_end_marker_at_eof(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # The guest closes the wire right after the marker with no trailing newline;
    # at EOF no byte can follow, so the marker is a whole line.
    qemu = _write_serial(tmp_path, _frame(b"eof-frame").rstrip("\n"))

    frame = run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert frame.payload == b"eof-frame"


def test_serial_end_marker_needs_its_newline_so_a_suffix_cannot_be_cut_off(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    frame = _frame(b"real-frame").rstrip("\n")  # stops right at @@COVE_END@@
    qemu = _fake_qemu(
        tmp_path,
        f"sys.stdout.write({frame!r})\n"
        "sys.stdout.flush()\n"
        "time.sleep(0.2)\n"
        "sys.stdout.write(' suffix\\n')\n"
        "sys.stdout.flush()\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    # The marker line is not whole until its newline: the suffix belongs to it,
    # so this is malformed framing, not a verified frame cut short.
    assert excinfo.value.code == ERR_FRAME_CORRUPT
    assert any("@@COVE_END@@ suffix" in line for line in excinfo.value.tail_lines)


def test_tcp_end_marker_needs_its_newline_so_a_suffix_cannot_be_cut_off(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(b"real-frame").rstrip("\n")
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        f"s.sendall({frame.encode()!r})\n"
        "time.sleep(0.2)\n"
        "s.sendall(b' suffix\\n')\n"
        "time.sleep(5)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=1)

    # Never accept the bare marker: the same line gained a suffix.
    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert "within 1s" in excinfo.value.message


def test_tcp_accepts_an_unterminated_final_end_marker_at_eof(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(b"tcp-eof-frame").rstrip("\n")
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        f"s.sendall({frame.encode()!r})\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    assert result.payload == b"tcp-eof-frame"


def test_tcp_ignores_a_second_concurrent_connection(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    (tmp_path / "frame.txt").write_text(_frame(b"second-connection"), encoding="utf-8")
    qemu = _fake_qemu(
        tmp_path,
        "import socket, time\n"
        "first = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "first.sendall(b'@@COVE_START@@\\nVERSION=1\\n')\n"
        "time.sleep(0.2)\n"
        "second = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "second.sendall((H / 'frame.txt').read_bytes())\n"
        "time.sleep(5)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=1)

    # One guest connection per boot: the complete second frame is never trusted,
    # because the first connection is the one the guest actually opened.
    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert "second-connection" not in excinfo.value.message


def test_tcp_client_is_nonblocking_so_the_deadline_still_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    # Connect and then send nothing: a blocking recv would wait out the guest.
    qemu = _fake_qemu(
        tmp_path,
        "import socket, time\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "time.sleep(30)\n",
    )

    # A spurious readiness report would let a blocking recv outlive the deadline.
    modes: list[bool] = []
    real_setblocking = socket.socket.setblocking

    def spy(self: socket.socket, flag: bool) -> None:
        modes.append(flag)
        real_setblocking(self, flag)

    monkeypatch.setattr(socket.socket, "setblocking", spy)

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.6)
    elapsed = time.monotonic() - started

    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert False in modes, "the accepted client socket must be nonblocking"
    assert elapsed <= 2, f"a silent guest blocked the deadline for {elapsed:.1f}s"


def test_tcp_serial_tail_keeps_a_line_split_across_teardown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    (tmp_path / "frame.txt").write_text(_frame(crc="deadbeef"), encoding="utf-8")
    # "split " is written while the frame is acquired; "line\n" only once the
    # host is tearing the child down. Both are the same serial line.
    qemu = _fake_qemu(
        tmp_path,
        "import signal, socket, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "sys.stdout.write('split ')\n"
        "sys.stdout.flush()\n"
        "time.sleep(0.2)\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.3)\n"
        "sys.stdout.write('line\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(30)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(
            ifs, qemu=qemu, transport="tcp", timeout=6, debug_serial=True
        )

    # No synthetic newline may split the line in the tail...
    assert "split line" in excinfo.value.tail_lines
    assert "split " not in excinfo.value.tail_lines
    # ... and --debug-serial echoes the same faithful bytes.
    assert "split line" in capsys.readouterr().err


def test_tcp_corrupt_frame_keeps_the_last_15_serial_lines(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    lines = "".join(f"serial-line-{line}\n" for line in range(1, 21))
    (tmp_path / "frame.txt").write_text(_frame(crc="deadbeef"), encoding="utf-8")
    qemu = _fake_qemu(
        tmp_path,
        f"sys.stdout.write({lines!r})\n"
        "sys.stdout.flush()\n"
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    error = excinfo.value
    assert error.code == ERR_FRAME_CORRUPT
    assert len(error.tail_lines) == 15
    assert "serial-line-20" in error.tail_lines


def test_tcp_guest_closing_mid_frame_is_a_frame_error_not_a_timeout(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall(b'@@COVE_START@@\\nVERSION=1\\nMODE=gcov\\n')\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    assert excinfo.value.code == ERR_FRAME_CORRUPT


def test_tcp_mid_frame_close_stays_corrupt_even_if_shutdown_is_slow(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    # Partial frame, then SIGTERM-ignoring guest: shutdown outlives the deadline,
    # but the early close must still be reported as framing, not as a timeout.
    qemu = _fake_qemu(
        tmp_path,
        "import socket, signal\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall(b'@@COVE_START@@\\nVERSION=1\\nMODE=gcov\\n')\n"
        "s.close()\n"
        "time.sleep(60)\n",
    )

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=1)

    assert excinfo.value.code == ERR_FRAME_CORRUPT
    assert time.monotonic() - started < 5


def test_tcp_guest_connecting_with_no_bytes_is_still_a_transport_error(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    started = time.monotonic()
    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert "within" not in excinfo.value.message, "this is not a deadline expiry"
    assert time.monotonic() - started < 4


def test_serial_bare_end_marker_open_past_the_deadline_is_a_timeout(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # The guest writes the marker but no newline and keeps the wire open. The
    # marker is only a whole line at EOF, and there is no EOF here: it is a slow
    # guest, not a verified frame.
    frame = _frame(b"real-frame").rstrip("\n")
    qemu = _fake_qemu(
        tmp_path,
        f"sys.stdout.write({frame!r})\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=0.4)

    assert excinfo.value.code == ERR_QEMU_TIMEOUT
    assert excinfo.value.timed_out is True


def test_serial_lone_cr_does_not_complete_the_end_marker_line(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # A lone \r is payload: the marker line is still open, so this is no frame.
    frame = _frame(b"real-frame").rstrip("\n") + "\rmore\n"
    qemu = _fake_qemu(
        tmp_path,
        f"sys.stdout.write({frame!r})\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=0.4)

    assert excinfo.value.code == ERR_QEMU_TIMEOUT


def test_debug_serial_decodes_utf8_split_across_reads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    frame = _frame(crc="deadbeef")
    qemu = _fake_qemu(
        tmp_path,
        "sys.stdout.buffer.write(b'caf\\xc3')\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(0.2)\n"
        "sys.stdout.buffer.write(b'\\xa9\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(0.1)\n"
        f"sys.stdout.buffer.write({frame.encode()!r})\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(0.2)\n",
    )

    with pytest.raises(RunnerError):
        run_qemu_harvest(ifs, qemu=qemu, timeout=5, debug_serial=True)

    err = capsys.readouterr().err
    assert "café" in err
    assert "\ufffd" not in err, "a split multi-byte character must not corrupt"


def test_serial_teardown_tail_includes_bytes_drained_after_shutdown(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    frame = _frame(crc="deadbeef")
    # The corrupt frame ends acquisition; the guest ignores SIGTERM long enough
    # to write one more serial line, which only the teardown drain can collect.
    qemu = _fake_qemu(
        tmp_path,
        "import signal\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"sys.stdout.write({frame!r})\n"
        "sys.stdout.flush()\n"
        "time.sleep(0.3)\n"
        "sys.stdout.write('serial-teardown-line\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(30)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=6)

    assert excinfo.value.code == ERR_FRAME_CORRUPT
    assert "serial-teardown-line" in excinfo.value.tail_lines


def test_tcp_teardown_tail_and_echo_decode_utf8_split_across_acquisition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(crc="deadbeef")
    (tmp_path / "frame.txt").write_text(frame, encoding="utf-8")
    # "pre \xc3" is serial read before the TCP frame; "\xa9 post\n" is written
    # only during teardown. The decoder must span both, or é corrupts.
    qemu = _fake_qemu(
        tmp_path,
        "import signal, socket\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "sys.stdout.buffer.write(b'pre \\xc3')\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(0.2)\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.3)\n"
        "sys.stdout.buffer.write(b'\\xa9 post\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(30)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(
            ifs, qemu=qemu, transport="tcp", timeout=6, debug_serial=True
        )

    assert "pre é post" in excinfo.value.tail_lines
    err = capsys.readouterr().err
    assert "pre é post" in err
    assert "\ufffd" not in err


def test_tcp_bare_end_marker_open_past_the_deadline_is_a_transport_timeout(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(b"real-frame").rstrip("\n")
    qemu = _fake_qemu(
        tmp_path,
        "import socket, time\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        f"s.sendall({frame.encode()!r})\n"
        "time.sleep(60)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.4)

    assert excinfo.value.code == ERR_TCP_TRANSPORT
    assert excinfo.value.timed_out is True
    assert "within 0.4s" in excinfo.value.message


def test_missing_stdout_still_reaps_the_child_and_closes_the_listener(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    seen: dict[str, subprocess.Popen[bytes]] = {}

    def spawn(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        # A real child, but with no stdout pipe: acquisition asserts on the
        # missing handle, and cleanup must still terminate, wait and close.
        seen["proc"] = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return seen["proc"]

    monkeypatch.setattr(runner, "_spawn", spawn)

    with pytest.raises(AssertionError):
        run_qemu_harvest(ifs, qemu="/bin/true", transport="tcp", timeout=1)

    proc = seen["proc"]
    assert proc.stdout is None
    assert proc.returncode is not None, "the child must be waited, not just signalled"
    with pytest.raises(ProcessLookupError):
        os.kill(proc.pid, 0)
    probe = socket.create_server(("127.0.0.1", runner.GUEST_TCP_PORT))
    probe.close()


def test_tcp_argv_requests_a_virtio_nic(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _write_serial(tmp_path, "no frame\n")

    with pytest.raises(RunnerError):
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.3)

    argv = json.loads((tmp_path / "argv.json").read_text())
    net = argv[argv.index("-device") + 1]
    assert net.startswith("virtio-net-pci,"), net
    assert "e1000" not in " ".join(argv)


def test_tcp_drain_does_not_hang_when_a_grandchild_holds_the_pipe(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(b"adcg-tcp")
    (tmp_path / "frame.txt").write_text(frame, encoding="utf-8")
    # The guest sends the frame, then leaves a grandchild alive that inherits
    # stdout and never exits: a blocking read-to-EOF would hang the host.
    qemu = _fake_qemu(
        tmp_path,
        "import socket, subprocess\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "subprocess.Popen(['sleep', '30'])\n"
        "sys.stdout.write('grandchild holds the pipe\\n')\n"
        "sys.stdout.flush()\n",
    )

    started = time.monotonic()
    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)
    elapsed = time.monotonic() - started

    assert result.payload == b"adcg-tcp"
    assert elapsed < 6 + 2, f"drain blocked for {elapsed:.1f}s"


def test_serial_teardown_drains_with_fds_above_selects_limit(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _frame(b"high-fd", seq=7))

    # select() dies with "filedescriptor out of range" above FD_SETSIZE (1024).
    # Hold enough descriptors that the child's pipe is allocated above it.
    held: list[int] = []
    try:
        while True:
            try:
                fd = os.open(os.devnull, os.O_RDONLY)
            except OSError as error:
                # A low RLIMIT_NOFILE (commonly 1024) legitimately caps the test.
                if error.errno in (errno.EMFILE, errno.ENFILE):
                    pytest.skip("RLIMIT_NOFILE is too low to raise an FD above FD_SETSIZE")
                raise
            held.append(fd)
            if fd > 1100:
                break
            if len(held) > 4096:
                pytest.skip("cannot raise a file descriptor above FD_SETSIZE")
        try:
            frame = run_qemu_harvest(ifs, qemu=qemu, timeout=5)
        except OSError as error:
            # The spawn itself can run out of descriptors while they are held.
            if error.errno in (errno.EMFILE, errno.ENFILE):
                pytest.skip("no descriptor left to spawn the child")
            raise
    finally:
        for fd in held:
            os.close(fd)

    assert frame.payload == b"high-fd"
    assert frame.seq == 7


def test_tcp_eof_before_the_deadline_stays_corrupt_when_teardown_crosses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    qemu = _fake_qemu(
        tmp_path,
        "import socket, time\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall(b'@@COVE_START@@\\nVERSION=1\\nMODE=gcov\\n')\n"
        "s.close()\n"
        "time.sleep(60)\n",
    )

    # The guest closes mid-frame in time; teardown is what crosses the deadline.
    # EOF must stay authoritative, not be relabelled by the later crossing.
    real_accept = runner._accept_frame
    closed = {"early": False}
    base = time.monotonic()
    real_monotonic = time.monotonic

    def accept(*args: object, **kwargs: object) -> object:
        attempt = real_accept(*args, **kwargs)  # type: ignore[arg-type]
        closed["early"] = True
        return attempt

    def crossed_clock() -> float:
        if closed["early"]:
            return base + 3600
        return real_monotonic()

    monkeypatch.setattr(runner, "_accept_frame", accept)
    monkeypatch.setattr(runner.time, "monotonic", crossed_clock)

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=1)

    assert excinfo.value.code == ERR_FRAME_CORRUPT
    assert excinfo.value.timed_out is False


def test_qemu_path_resolves_a_caller_relative_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    binary = tmp_path / "bin" / "qemu-system-x86_64"
    binary.parent.mkdir()
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o755)

    assert runner._qemu_path("bin/qemu-system-x86_64", None) == str(binary.resolve())


def test_qemu_path_resolves_a_bare_name_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "bin" / "qemu-system-x86_64"
    binary.parent.mkdir()
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary.parent}{os.pathsep}{os.environ['PATH']}")

    assert runner._qemu_path(None, None) == str(binary.resolve())


def test_qemu_path_absolutizes_a_relative_path_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    binary = tmp_path / "bin" / "qemu-system-x86_64"
    binary.parent.mkdir()
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o755)

    # An explicit search_path and a bare override are both caller-relative.
    assert runner._qemu_path(None, "bin") == str(binary.resolve())
    assert runner._qemu_path("qemu-system-x86_64", "bin") == str(binary.resolve())
    monkeypatch.setenv("PATH", f"bin{os.pathsep}{os.environ['PATH']}")
    assert runner._qemu_path(None, None) == str(binary.resolve())


def test_qemu_path_preserves_symlink_traversal_in_a_relative_path_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # bin is a symlink to sdk/bin, so 'bin/..' means sdk/, not the checkout root:
    # lexical collapsing (abspath) would look for a qemu that does not exist.
    repo = tmp_path / "repo"
    repo.mkdir()
    sdk = tmp_path / "sdk"
    (sdk / "bin").mkdir(parents=True)
    binary = sdk / "qemu-system-x86_64"
    binary.write_bytes(b"#!/bin/sh\n")
    binary.chmod(0o755)
    (repo / "bin").symlink_to(sdk / "bin", target_is_directory=True)
    monkeypatch.chdir(repo)

    # Both the bare-name and explicit-override lookups go through shutil.which.
    for qemu in (None, "qemu-system-x86_64"):
        found = runner._qemu_path(qemu, "bin/..")

        assert Path(found).is_file(), found
        assert os.path.realpath(found) == os.path.realpath(binary)


def test_spawn_with_a_relative_search_path_survives_cwd_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    ifs = repo / "cove.ifs"
    ifs.write_bytes(b"ifs")
    bin_dir = repo / "bin"
    bin_dir.mkdir()
    (bin_dir / "serial.txt").write_text(_frame(b"relative-path"), encoding="utf-8")
    script = bin_dir / "qemu-system-x86_64"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "from pathlib import Path\n"
        "print((Path(__file__).resolve().parent / 'serial.txt').read_text(), end='')\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    monkeypatch.chdir(repo)

    frame = run_qemu_harvest(ifs, qemu=None, search_path="bin", timeout=5)

    assert frame.payload == b"relative-path"
