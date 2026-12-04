"""Ephemeral ``qemu-system-x86_64`` boot harness for live QNX harvests.

One call boots one throw-away VM, reads exactly one ``@@COVE_START@@ ...
@@COVE_END@@`` frame from ``/dev/ser1`` (or from a TCP sink) and reaps the child.
Nothing here ever touches Docker, KVM/libvirt or the host ``/tmp``.
"""

from __future__ import annotations

import codecs
import os
import selectors
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

from cove.framing import FrameError, FramePayload, extract_frame, split_lines
from cove.models import _staging_dir

ERR_QEMU_TIMEOUT = "ERR_QEMU_TIMEOUT"
ERR_FRAME_CORRUPT = "ERR_FRAME_CORRUPT"
ERR_TCP_TRANSPORT = "ERR_TCP_TRANSPORT"

# The last 15 serial lines are always kept on an error; see cove.framing.
TAIL_LINES = 15
DEFAULT_TIMEOUT_S = 15.0
TRANSPORTS = ("ser1", "tcp")
# The target-side exporter's default (coverage_resmgr.c COVE_TCP_PORT).
GUEST_TCP_PORT = 5005
_END = b"@@COVE_END@@"
# Short terminate grace, then SIGKILL; boot and shutdown share one deadline.
_TERM_GRACE_S = 1.0


class RunnerError(Exception):
    """A live harvest that cannot be trusted; ``tail_lines`` holds the serial tail."""

    def __init__(
        self,
        code: str,
        message: str,
        tail_lines: tuple[str, ...] = (),
        *,
        timed_out: bool = False,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.tail_lines = tuple(tail_lines)
        # A deadline expiry is also a ``--debug-serial`` diagnostic request, even
        # when the transport names a different code (TCP).
        self.timed_out = timed_out


def _tail(text: str) -> tuple[str, ...]:
    return tuple(split_lines(text)[-TAIL_LINES:])


def _qemu_path(qemu: str | None, search_path: str | None) -> str:
    """Resolve the executable against the caller's cwd, before cwd=.scratch/.

    ``shutil.which`` can return a path relative to a relative ``PATH`` entry, so
    the result is made absolute: the child runs with cwd=.scratch/ and would
    otherwise look for ``bin/qemu`` inside the staging dir.
    """
    if qemu is not None and os.sep not in os.fspath(qemu):
        found = shutil.which(os.fspath(qemu), path=search_path)
        if found is None:
            raise ValueError(f"qemu-system-x86_64 not found: {qemu}")
        # absolute(), not abspath(): abspath collapses 'bin/..' lexically, which
        # breaks symlink traversal (bin -> libexec, so bin/../x is libexec's sibling).
        return str(Path(found).absolute())
    if qemu is not None:
        if not Path(qemu).is_file():
            raise ValueError(f"qemu-system-x86_64 not found: {qemu}")
        return str(Path(qemu).resolve())
    found = shutil.which("qemu-system-x86_64", path=search_path)
    if found is None:
        raise ValueError("qemu-system-x86_64 not found on PATH")
    return str(Path(found).absolute())


def _argv(qemu: str, ifs: Path, *, net: bool = False) -> list[str]:
    """Explicit argv elements: no shell, so a path with spaces stays one argument.

    ``ifs`` is resolved because the child runs with ``cwd=.scratch``; a relative
    ``--ifs`` would otherwise resolve against the staging dir and vanish.
    """
    argv = [
        qemu,
        "-cpu", "max",
        "-m", "256",
        "-nographic",
        "-no-reboot",
        "-kernel", str(ifs.resolve()),
    ]
    if net:
        # slirp only: a guest connect to 10.0.2.2:COVE_TCP_PORT lands on the
        # host's loopback listener. hostfwd is the opposite direction, so it is
        # deliberately not used here. virtio-net-pci is the device the QNX
        # ``vtnet`` driver binds to, unlike the older e1000 emulation.
        argv += ["-netdev", "user,id=cove", "-device", "virtio-net-pci,netdev=cove"]
    return argv


def _spawn(argv: list[str], cwd: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
        shell=False,
    )


def _terminate(proc: subprocess.Popen[bytes], deadline: float) -> None:
    """terminate -> (short grace) -> kill -> (reap), all inside one deadline.

    The shutdown budget is whatever is left of the harvest deadline, so boot and
    shutdown share one absolute deadline instead of each getting its own.
    """
    if proc.poll() is not None:
        return
    # An already-expired deadline means "kill promptly": no polite SIGTERM wait.
    budget = deadline - time.monotonic()
    if budget > 0:
        proc.terminate()
        try:
            proc.wait(timeout=min(_TERM_GRACE_S, budget))
            return
        except subprocess.TimeoutExpired:
            pass
    # SIGKILL cannot be ignored; never wait on a child that ignores SIGTERM.
    proc.kill()
    # Reap promptly: the remaining budget only, plus a tiny floor so a SIGKILL
    # that lands right on the deadline still reaps instead of leaving a zombie.
    try:
        proc.wait(timeout=max(deadline - time.monotonic(), 0.1))
    except subprocess.TimeoutExpired:  # pragma: no cover - unkillable in-kernel child
        pass  # nothing more can be done; never mask the harvest's own error


def _echo(chunk: bytes, enabled: bool, decoder: codecs.IncrementalDecoder) -> None:
    """Echo raw bytes, one incremental UTF-8 decoder for the whole run.

    A multi-byte character split across reads (or across teardown) is buffered by
    the decoder instead of becoming U+FFFD.
    """
    if enabled and chunk:
        print(decoder.decode(chunk), end="", file=sys.stderr)


def _end_line(seen: bytes, *, eof: bool = False) -> bool:
    """True when a whole ``@@COVE_END@@`` line is present.

    While the stream is open the marker is not an end until its newline arrives:
    the writer may still append ``" suffix\\n"`` to the same line. Only at EOF is
    an unterminated final marker accepted, since no byte can follow it. Lines use
    exactly ``framing.split_lines``' rule: split on ``\n``, then drop one optional
    trailing ``\r``; a lone ``\r`` never ends a line.
    """
    whole = seen.split(b"\n")
    if not eof:
        whole = whole[:-1]  # the final element is an unterminated line
    return any(line.removesuffix(b"\r") == _END for line in whole)


class _SerialReader:
    """Incrementally reads a child pipe, keeping every byte seen."""

    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.raw = b""

    def read(self) -> bytes:
        chunk = os.read(self.fd, 65536)
        self.raw += chunk
        return chunk

    def text(self) -> str:
        return self.raw.decode("utf-8", "replace")


def _decoder() -> codecs.IncrementalDecoder:
    return codecs.getincrementaldecoder("utf-8")("replace")


def _serial_harvest(
    qemu: str, ifs: Path, scratch: Path, timeout: float, debug_serial: bool
) -> FramePayload:
    deadline = time.monotonic() + timeout
    decoder = _decoder()
    received = b""
    eof_reached = False
    proc = _spawn(_argv(qemu, ifs), scratch)
    # Cleanup is live from the instant the child exists.
    try:
        assert proc.stdout is not None
        reader = _SerialReader(proc.stdout.fileno())
        selector = selectors.DefaultSelector()
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while not _end_line(reader.raw):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break  # timeout is reported below, with the tail we have
                if not selector.select(remaining):
                    continue  # bounded wait expired; the deadline check owns it
                chunk = reader.read()
                _echo(chunk, debug_serial, decoder)
                if not chunk:
                    eof_reached = True
                    break  # guest closed the wire; parse whatever arrived
        finally:
            selector.close()
        # Actual EOF and deadline expiry are separate facts: a wire still open at
        # the deadline is a slow guest, even if it already wrote a bare marker.
        timed_out = (
            not eof_reached
            and time.monotonic() >= deadline
            and not _end_line(reader.raw)
        )
        received = reader.raw
    finally:
        serial = _teardown_serial(proc, deadline, decoder, debug_serial, received)

    if timed_out:
        exited = proc.returncode
        detail = (
            f"qemu exited with status {exited} before a complete frame"
            if exited not in (None, 0)
            else f"no complete frame from {ifs.name} within {timeout:g}s"
        )
        raise RunnerError(ERR_QEMU_TIMEOUT, detail, _tail(serial), timed_out=True)

    # Frame parsing sees strictly the bytes received before teardown; the drained
    # bytes only complete the echo and the diagnostic tail.
    text = received.decode("utf-8", "replace")
    try:
        return extract_frame(text)
    except FrameError as error:
        # The drain only ever enriches the diagnostic tail, never the frame. A
        # marker that is whole at EOF makes the fault framing, not a slow guest,
        # but a bare marker while the stream stayed open was already a timeout.
        raise RunnerError(ERR_FRAME_CORRUPT, error.message, _tail(serial)) from None


def _teardown_serial(
    proc: subprocess.Popen[bytes],
    deadline: float,
    decoder: codecs.IncrementalDecoder,
    debug_serial: bool,
    received: bytes,
) -> str:
    """Reap the child, then decode ``received`` plus its buffered teardown bytes."""
    _terminate(proc, deadline)
    drained = _drain(proc, debug_serial=debug_serial, decoder=decoder)
    if debug_serial:
        print(decoder.decode(b"", final=True), end="", file=sys.stderr)
    return (received + drained).decode("utf-8", "replace")


def _drain(
    proc: subprocess.Popen[bytes],
    limit: int = 65536,
    budget: float = 0.0,
    debug_serial: bool = False,
    decoder: codecs.IncrementalDecoder | None = None,
) -> bytes:
    """Read only what serial QEMU already buffered after it was reaped.

    A bare ``read()`` would hang if a grandchild still holds the pipe, so this is
    non-blocking: with the default zero budget it drains buffered bytes and stops.
    """
    if decoder is None:
        decoder = _decoder()
    if proc.stdout is None:  # pragma: no cover - Popen always pipes stdout here
        return b""
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    chunks: list[bytes] = []
    total = 0
    deadline = time.monotonic() + budget
    selector: selectors.BaseSelector | None = None
    try:
        selector = selectors.DefaultSelector()
        selector.register(fd, selectors.EVENT_READ)
        while total < limit:
            remaining = max(deadline - time.monotonic(), 0.0)
            if not selector.select(remaining):
                break
            try:
                chunk = os.read(fd, min(65536, limit - total))
            except BlockingIOError:
                continue
            except OSError:
                break
            if not chunk:
                break  # EOF: the last writer closed
            _echo(chunk, debug_serial, decoder)
            chunks.append(chunk)
            total += len(chunk)
    finally:
        # The pipe must close even when the selector itself could not be built
        # (EMFILE and friends): a leaked fd outlives the reaped child.
        try:
            if selector is not None:
                selector.close()
        finally:
            proc.stdout.close()
    return b"".join(chunks)


class _FrameAttempt(NamedTuple):
    """What one host connection produced, with EOF and deadline kept distinct."""

    text: str | None
    transport_error: OSError | None
    partial: str
    eof: bool  # the guest closed the connection before the deadline


def _accept_frame(
    listener: socket.socket,
    reader: _SerialReader,
    deadline: float,
    debug_serial: bool,
    decoder: codecs.IncrementalDecoder,
) -> _FrameAttempt:
    """One host-side connection carrying one frame.

    Returns a complete frame, a transport error, a partial frame closed early
    (``eof``), or nothing yet (deadline expiry). Serial is drained at the same
    time so a full pipe cannot stall the guest before it connects.
    """
    selector = selectors.DefaultSelector()
    connection: socket.socket | None = None
    data = b""
    try:
        # Explicit tags: fileobj identity is not enough once the listener is gone.
        selector.register(listener, selectors.EVENT_READ, "listen")
        selector.register(reader.fd, selectors.EVENT_READ, "serial")
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return _FrameAttempt(None, None, "", False)
            for key, _ in selector.select(remaining):
                if key.data == "listen":
                    try:
                        connection, _ = listener.accept()
                    except OSError as error:
                        return _FrameAttempt(None, error, "", False)
                    # One guest connection per boot: stop accepting immediately.
                    selector.unregister(listener)
                    # Nonblocking so a slow guest cannot outlive the deadline.
                    connection.setblocking(False)
                    selector.register(connection, selectors.EVENT_READ, "client")
                    break
                if key.data == "client":
                    try:
                        chunk = connection.recv(65536)
                    except BlockingIOError:
                        # Spurious readiness: the socket stays registered.
                        break
                    except OSError as error:
                        return _FrameAttempt(None, error, "", False)
                    selector.unregister(connection)
                    if not chunk:
                        # A clean close is not a transport fault; partial bytes are
                        # incomplete framing and get reported as such. A final
                        # unterminated @@COVE_END@@ is a whole line at EOF.
                        if _end_line(data, eof=True):
                            return _FrameAttempt(
                                data.decode("utf-8", "replace"), None, "", True
                            )
                        return _FrameAttempt(
                            None, None, data.decode("utf-8", "replace"), True
                        )
                    data += chunk
                    if _end_line(data):
                        return _FrameAttempt(
                            data.decode("utf-8", "replace"), None, "", True
                        )
                    selector.register(connection, selectors.EVENT_READ, "client")
                    break
                if key.data != "serial":  # pragma: no cover - no other tags exist
                    continue
                chunk = reader.read()
                _echo(chunk, debug_serial, decoder)
                if not chunk:
                    selector.unregister(reader.fd)
                    break
    finally:
        selector.close()
        if connection is not None:
            connection.close()


def _listen() -> socket.socket:
    """The loopback listener the guest's slirp connection lands on."""
    try:
        return socket.create_server(("127.0.0.1", GUEST_TCP_PORT))
    except OSError as error:
        raise RunnerError(
            ERR_TCP_TRANSPORT,
            f"cannot listen on 127.0.0.1:{GUEST_TCP_PORT} for the guest TCP "
            f"harvest: {error} (no fallback to /dev/ser1)",
        ) from None


def _tcp_harvest(
    qemu: str, ifs: Path, scratch: Path, timeout: float, debug_serial: bool
) -> FramePayload:
    decoder = _decoder()
    deadline = time.monotonic() + timeout
    # The guest always connects to 10.0.2.2:<GUEST_TCP_PORT>; slirp maps that to
    # host loopback, so the host must own that port. Cleanup is live from the
    # instant each resource exists, with nothing between acquisition and try.
    listener = _listen()
    try:
        received = b""
        proc = _spawn(_argv(qemu, ifs, net=True), scratch)
        try:
            assert proc.stdout is not None
            reader = _SerialReader(proc.stdout.fileno())
            attempt = _accept_frame(
                listener, reader, deadline, debug_serial, decoder
            )
            # Capture expiry before shutdown, so a slow SIGTERM grace cannot turn
            # an early close into a bogus deadline expiry.
            expired = time.monotonic() >= deadline
            received = reader.raw
        finally:
            serial_text = _teardown_serial(
                proc, deadline, decoder, debug_serial, received
            )
    finally:
        listener.close()

    tail = _tail(serial_text)
    if attempt.text is None:
        if attempt.transport_error is not None:
            detail = (
                f"tcp transport failed on 127.0.0.1:{GUEST_TCP_PORT}: "
                f"{attempt.transport_error!r} (no fallback to /dev/ser1)"
            )
            raise RunnerError(ERR_TCP_TRANSPORT, detail, tail)
        if attempt.eof and attempt.partial:
            # The guest closed mid-frame before the deadline. That is framing,
            # even if teardown later crosses the deadline; EOF and expiry are
            # separate facts and the early one is authoritative.
            try:
                extract_frame(attempt.partial)
            except FrameError as error:
                raise RunnerError(ERR_FRAME_CORRUPT, error.message, tail) from None
            raise RunnerError(
                ERR_FRAME_CORRUPT,
                "tcp connection closed before @@COVE_END@@",
                tail,
            )
        # A clean close with no bytes is not a deadline expiry, even if shutdown
        # happens to end past the deadline.
        expired = expired and not attempt.eof
        detail = (
            f"tcp harvest on 127.0.0.1:{GUEST_TCP_PORT} received no frame "
            f"within {timeout:g}s (no fallback to /dev/ser1)"
            if expired
            else f"tcp connection on 127.0.0.1:{GUEST_TCP_PORT} carried no frame "
            "and closed (no fallback to /dev/ser1)"
        )
        raise RunnerError(ERR_TCP_TRANSPORT, detail, tail, timed_out=expired)
    try:
        return extract_frame(attempt.text)
    except FrameError as error:
        # The serial tail is the diagnostic, not the TCP payload it mirrors.
        raise RunnerError(ERR_FRAME_CORRUPT, error.message, tail) from None


def run_qemu_harvest(
    ifs_path: Path,
    *,
    transport: str = "ser1",
    timeout: float = DEFAULT_TIMEOUT_S,
    debug_serial: bool = False,
    qemu: str | None = None,
    search_path: str | None = None,
) -> FramePayload:
    """Boot ``ifs_path`` once and return its verified frame.

    ``transport="tcp"`` fails closed with ``ERR_TCP_TRANSPORT``; it never falls
    back to serial, to ``--demo`` or to cached fixtures. TCP needs a guest IFS
    that includes the network stack (``io-sock``, ``pci-server`` and the
    ``vtnet`` driver), which the minimal serial image does not ship.
    """
    ifs = Path(ifs_path)
    if not ifs.is_file():
        raise ValueError(f"IFS image not found: {ifs}")
    if transport not in TRANSPORTS:
        raise ValueError(f"unknown transport {transport!r}; expected one of {TRANSPORTS}")
    if timeout <= 0:
        raise ValueError(f"timeout must be positive, got {timeout!r}")
    qemu_exe = _qemu_path(qemu, search_path)
    # Any stray QEMU file (a monitor socket, a lock) lands in .scratch, never here,
    # and never beside an --ifs that lives outside the checkout.
    scratch = _staging_dir(ifs, require_repo=True)

    if transport == "tcp":
        return _tcp_harvest(qemu_exe, ifs, scratch, timeout, debug_serial)
    return _serial_harvest(qemu_exe, ifs, scratch, timeout, debug_serial)
