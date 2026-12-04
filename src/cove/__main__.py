"""``cove`` command line: plan, apply, undo and a loopback-only static server."""

from __future__ import annotations

import argparse
import functools
import os
import shlex
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cove.demo import load_demo_harvests
from cove.models import (
    Harvest,
    PlanResult,
    _staging_dir,
    apply_lockfile,
    load_lockfile,
    undo_lockfile,
)
from cove.planner import reconcile
from cove.render import render_cli, render_html
from cove.runner import RunnerError, run_qemu_harvest
from cove.symbolizer import symbolize_frame

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
DEFAULT_LOCK = FIXTURES / "coverage.lock"


def _error(message: str) -> int:
    print(f"cove: error: {message}", file=sys.stderr)
    return 2


def _atomic_write_text(path: Path, text: str) -> None:
    """Stage under the repo ``.scratch/``, then one atomic replace onto ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # shortcut: a different filesystem for .scratch raises EXDEV and the CLI reports it; merge them if hit
    fd, tmp = tempfile.mkstemp(
        dir=_staging_dir(path), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        # mkstemp is 0600; the report is a shareable artifact, so honour the umask.
        umask = os.umask(0)
        os.umask(umask)
        Path(tmp).chmod(0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _demo_result(
    lock_path: Path,
    unstable: bool,
    repro: str,
    file_filter: str | None = None,
) -> PlanResult:
    run1, run2 = load_demo_harvests(FIXTURES, unstable=unstable)
    return reconcile(
        run1,
        run2,
        load_lockfile(lock_path),
        ROOT,
        demo_mode=True,
        repro_command=repro,
        file_filter=file_filter,
    )


def _notes_beside(ifs: Path) -> Path | None:
    """The fixture's .gcno, under the stable name scripts/build_ifs.sh installs."""
    for candidate in (ifs.with_suffix(".gcno"), ifs.parent / "hal_qnx.gcno"):
        if candidate.is_file():
            return candidate
    return None


def _companion_artifacts(ifs: Path) -> tuple[Path, ...]:
    """Files a live boot reads or writes beside --ifs; --html must not clobber them."""
    gcno = _notes_beside(ifs)
    companions = [
        ifs,
        ifs.with_suffix(".gcno"),
        ifs.parent / "hal_qnx.gcno",
        ifs.parent / "hal_qnx.elf",
        ifs.with_suffix(".elf"),
    ]
    if gcno is not None:
        companions.append(gcno)
    return tuple(companions)


def _guard_html_destination(
    html_path: Path, ifs: Path | None, lock_path: Path, file_filter: str | None
) -> str | None:
    """Reject a --html that would overwrite a plan input or a live companion."""
    try:
        destination = html_path.resolve()
        guarded = [(lock_path, "--lock")]
        if file_filter is not None:
            guarded.append((Path(file_filter), "--file"))
        if ifs is not None:
            guarded += [(path, "--ifs artifacts") for path in _companion_artifacts(ifs)]
        for path, label in guarded:
            if destination == path.resolve():
                return (
                    f"--html {html_path} would overwrite {label} ({path}); "
                    "pick another path"
                )
    except OSError as error:
        return f"cannot resolve --html {html_path}: {error}"
    return None


def _live_harvests(args: argparse.Namespace) -> tuple[Harvest, Harvest]:
    """Two consecutive live boots under the fixed sequence, symbolized twice."""
    ifs = Path(args.ifs)
    runs: list[Harvest] = []
    for _ in range(2):
        frame = run_qemu_harvest(
            ifs,
            transport=args.transport,
            timeout=args.timeout,
            debug_serial=args.debug_serial,
        )
        if frame.mode == "gcov":
            gcno = _notes_beside(ifs)
            if gcno is None:
                raise ValueError(
                    f"missing gcov notes for --ifs {ifs}: expected "
                    f"{ifs.with_suffix('.gcno')} (run make build-ifs)"
                )
            runs.append(symbolize_frame(frame, mode="gcov", gcno=gcno, source_root=ROOT))
            continue
        elf = ifs.parent / "hal_qnx.elf"
        if not elf.is_file():
            raise ValueError(f"pc harvest needs the ELF binary {elf}")
        runs.append(symbolize_frame(frame, mode="pc", elf=elf, source_root=ROOT))
    return runs[0], runs[1]


def _repro_command(args: argparse.Namespace, argv: list[str] | None) -> str:
    """Replay the effective plan args (flags, filter, paths) exactly as given."""
    tokens = ["plan", *(sys.argv[1:] if argv is None else argv[1:])]
    # A replay must name the same lock and report even when the caller relied on defaults.
    effective = [("--lock", args.lock), ("--html", args.html)]
    if args.ifs is not None:
        # Live knobs are effective even at their defaults; a replay that omits
        # them would silently replay a different run.
        effective += [("--transport", args.transport), ("--timeout", str(args.timeout))]
    for flag, value in effective:
        if not any(token == flag or token.startswith(f"{flag}=") for token in tokens):
            tokens += [flag, str(value)]
    return shlex.join(["python3", "-m", "cove", *tokens])


def _plan(args: argparse.Namespace, argv: list[str] | None = None) -> int:
    if args.ifs is not None and args.demo:
        return _error("--ifs and --demo are mutually exclusive; pass exactly one")
    html_path = Path(args.html)
    lock_path = Path(args.lock)

    if args.ifs is not None:
        return _live_plan(args, argv, html_path, lock_path)

    if not args.demo:
        return _error("plan needs --demo (cached QNX 8.0 fixture) or --ifs <path>")

    overwrite = _guard_html_destination(html_path, None, lock_path, args.file)
    if overwrite is not None:
        return _error(overwrite)

    repro = _repro_command(args, argv)
    try:
        result = _demo_result(lock_path, args.demo_unstable, repro, file_filter=args.file)
    except (OSError, ValueError) as error:
        return _error(f"cannot reconcile {args.lock}: {error}")

    # Write first: a failed write must not print an HTML path or an Exit line.
    try:
        _atomic_write_text(html_path, render_html(result, lock_path=args.lock))
    except (OSError, ValueError) as error:
        return _error(f"cannot write HTML report {html_path}: {error}")
    print(render_cli(result, report_path=str(html_path)), end="")
    return result.exit_code


def _render_options(args: argparse.Namespace) -> dict[str, object]:
    """Effective live knobs the generated report commands must replay."""
    if args.ifs is None:
        return {}
    return {
        "ifs": args.ifs,
        "transport": args.transport,
        "timeout": args.timeout,
        "debug_serial": args.debug_serial,
    }


def _live_plan(
    args: argparse.Namespace,
    argv: list[str] | None,
    html_path: Path,
    lock_path: Path,
) -> int:
    """Fail closed on any runner/symbolizer fault; never replay --demo."""
    overwrite = _guard_html_destination(
        html_path, Path(args.ifs), lock_path, args.file
    )
    if overwrite is not None:
        return _error(overwrite)

    repro = _repro_command(args, argv)
    try:
        run1, run2 = _live_harvests(args)
        result = reconcile(
            run1,
            run2,
            load_lockfile(lock_path),
            ROOT,
            demo_mode=False,
            repro_command=repro,
            file_filter=args.file,
        )
    except RunnerError as error:
        _print_runner_error(error, args)
        return 2
    except (OSError, ValueError) as error:
        return _error(f"cannot reconcile {args.lock}: {error}")

    try:
        _atomic_write_text(
            html_path,
            render_html(result, lock_path=args.lock, live=_render_options(args)),
        )
    except (OSError, ValueError) as error:
        return _error(f"cannot write HTML report {html_path}: {error}")
    print(render_cli(result, report_path=str(html_path)), end="")
    return result.exit_code


def _retry_command(args: argparse.Namespace, *, debug_serial: bool = False) -> str:
    """A copy-pasteable replay of the effective live args, same subcommand."""
    tokens = [args.command, f"--ifs={args.ifs}", f"--lock={args.lock}"]
    html = getattr(args, "html", None)
    if html is not None:
        tokens.append(f"--html={html}")
    file_filter = getattr(args, "file", None)
    if file_filter is not None:
        tokens.append(f"--file={file_filter}")
    if args.transport is not None:
        tokens.append(f"--transport={args.transport}")
    if args.timeout is not None:
        tokens.append(f"--timeout={args.timeout}")
    if debug_serial or args.debug_serial:
        tokens.append("--debug-serial")
    return shlex.join(["python3", "-m", "cove", *tokens])


def _print_runner_error(error: RunnerError, args: argparse.Namespace) -> None:
    print(f"cove: error: {error.code}: {error.message}", file=sys.stderr)
    for line in error.tail_lines:
        print(f"  | {line}", file=sys.stderr)
    if error.code == "ERR_QEMU_TIMEOUT" or error.timed_out:
        # A deadline expiry's whole diagnostic is the echoed serial, so --debug-serial
        # is forced on, whatever transport named the code (TCP says ERR_TCP_TRANSPORT).
        print("  retry with serial echoed:", file=sys.stderr)
        print(f"    {_retry_command(args, debug_serial=True)}", file=sys.stderr)
        print(
            "  no live target available? disclose the cached fixture instead:",
            file=sys.stderr,
        )
        # Same subcommand, --lock and (for plan) --html, so the disclosed run is
        # comparable to this one; apply has no --html.
        tokens = [args.command, "--demo", f"--lock={args.lock}"]
        if args.command == "plan":
            tokens.append(f"--html={getattr(args, 'html', None) or 'out/report.html'}")
        print(f"    {shlex.join(['python3', '-m', 'cove', *tokens])}", file=sys.stderr)
    elif error.code in ("ERR_FRAME_CORRUPT", "ERR_TCP_TRANSPORT"):
        print("  retry:", file=sys.stderr)
        # The corrupt retry keeps whatever the caller asked for, so the replay is
        # the same run again rather than a quieter or noisier one.
        print(f"    {_retry_command(args)}", file=sys.stderr)


def _apply(args: argparse.Namespace) -> int:
    if args.ifs is not None and args.demo:
        return _error("--ifs and --demo are mutually exclusive; pass exactly one")
    lock_path = Path(args.lock)
    if args.ifs is not None:
        return _live_apply(args, lock_path)
    if not args.demo:
        return _error("apply needs --demo (cached QNX 8.0 fixture) or --ifs <path>")
    try:
        run1, run2 = load_demo_harvests(FIXTURES)
        result = reconcile(run1, run2, load_lockfile(lock_path), ROOT, demo_mode=True)
    except (OSError, ValueError) as error:
        return _error(f"cannot reconcile {args.lock}: {error}")
    if result.verdict == "UNSTABLE":
        print(
            "cove: refusing to apply an untrusted plan (UNSTABLE); "
            "both harvests must match before the baseline moves.",
            file=sys.stderr,
        )
        return result.exit_code

    try:
        backup = apply_lockfile(run1, lock_path)
    except (OSError, ValueError) as error:
        return _error(f"cannot apply {args.lock}: {error}")
    print(f"Applied dual harvest to {lock_path}")
    print(f"Backup saved at {backup}")
    return 0


def _live_apply(args: argparse.Namespace, lock_path: Path) -> int:
    """Promote a stable live harvest; a runner fault never moves the baseline."""
    try:
        run1, run2 = _live_harvests(args)
        result = reconcile(run1, run2, load_lockfile(lock_path), ROOT, demo_mode=False)
    except RunnerError as error:
        _print_runner_error(error, args)
        return 2
    except (OSError, ValueError) as error:
        return _error(f"cannot reconcile {args.lock}: {error}")
    if result.verdict == "UNSTABLE":
        print(
            "cove: refusing to apply an untrusted plan (UNSTABLE); "
            "both harvests must match before the baseline moves.",
            file=sys.stderr,
        )
        return result.exit_code

    try:
        backup = apply_lockfile(run1, lock_path)
    except (OSError, ValueError) as error:
        return _error(f"cannot apply {args.lock}: {error}")
    print(f"Applied dual harvest to {lock_path}")
    print(f"Backup saved at {backup}")
    return 0


def _undo(args: argparse.Namespace) -> int:
    try:
        undo_lockfile(Path(args.lock))
    except FileNotFoundError:
        return _error(
            f"no backup at {args.lock}.bak; nothing to undo (run apply first)"
        )
    except (OSError, ValueError) as error:
        return _error(f"cannot undo {args.lock}: {error}")
    print(f"Restored {args.lock} from backup")
    return 0


def _make_server(directory: Path, port: int) -> ThreadingHTTPServer:
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(directory))
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def _serve(args: argparse.Namespace) -> int:
    directory = Path(args.dir)
    if not directory.is_dir():
        return _error(f"--dir {directory} is not a directory")
    try:
        server = _make_server(directory, args.port)
    except OSError as error:
        return _error(f"cannot bind 127.0.0.1:{args.port}: {error}")
    host, port = server.server_address
    print(f"Serving {directory} at http://{host}:{port}/ (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


class _Parser(argparse.ArgumentParser):
    """argparse exits on bad input; the CLI contract is ``main() -> int``."""

    def exit(self, status: int = 0, message: str | None = None) -> None:
        if message:
            print(message, file=sys.stderr, end="")
        raise _UsageExit(status)


class _UsageExit(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="cove", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan", help="print a Terraform-style coverage plan")
    plan.add_argument("--ifs", help="live QNX IFS boot image")
    plan.add_argument("--lock", default=str(DEFAULT_LOCK), help="coverage.lock path")
    plan.add_argument("--html", default="out/report.html", help="HTML report output path")
    plan.add_argument("--file", help="limit the diff to one source file")
    plan.add_argument("--transport", choices=("ser1", "tcp"), default="ser1")
    plan.add_argument("--timeout", type=int, default=15)
    plan.add_argument("--debug-serial", action="store_true")
    plan.add_argument("--demo", action="store_true", help="use the cached QNX 8.0 fixture")
    plan.add_argument("--demo-unstable", action="store_true", help="replay the flaky run 2")
    plan.set_defaults(handler=_plan)

    apply = commands.add_parser("apply", help="promote the current harvest to the baseline")
    apply.add_argument("--ifs", help="live QNX IFS boot image")
    apply.add_argument("--demo", action="store_true")
    apply.add_argument("--lock", default=str(DEFAULT_LOCK), help="coverage.lock path")
    apply.add_argument("--transport", choices=("ser1", "tcp"), default="ser1")
    apply.add_argument("--timeout", type=int, default=15)
    apply.add_argument("--debug-serial", action="store_true")
    apply.set_defaults(handler=_apply)

    undo = commands.add_parser("undo", help="restore coverage.lock from its .bak")
    undo.add_argument("--lock", default=str(DEFAULT_LOCK), help="coverage.lock path")
    undo.set_defaults(handler=_undo)

    serve = commands.add_parser("serve", help="serve a report dir on 127.0.0.1")
    serve.add_argument("--dir", default="out")
    serve.add_argument("--port", type=int, default=8080)
    serve.set_defaults(handler=_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command; 0 PASS, 1 DRIFT/UNSTABLE, 2 usage or environment error."""
    raw = sys.argv[1:] if argv is None else list(argv)
    try:
        args = _parser().parse_args(raw)
    except _UsageExit as stop:
        return stop.status
    if args.handler is _plan:
        return _plan(args, raw)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
