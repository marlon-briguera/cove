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
    PlanResult,
    _staging_dir,
    apply_lockfile,
    load_lockfile,
    undo_lockfile,
)
from cove.planner import reconcile
from cove.render import render_cli, render_html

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


def _repro_command(args: argparse.Namespace, argv: list[str] | None) -> str:
    """Replay the effective plan args (flags, filter, paths) exactly as given."""
    tokens = ["plan", *(sys.argv[1:] if argv is None else argv[1:])]
    # A replay must name the same lock and report even when the caller relied on defaults.
    for flag, value in (("--lock", args.lock), ("--html", args.html)):
        if not any(token == flag or token.startswith(f"{flag}=") for token in tokens):
            tokens += [flag, value]
    return shlex.join(["python3", "-m", "cove", *tokens])


def _plan(args: argparse.Namespace, argv: list[str] | None = None) -> int:
    if args.ifs is not None:
        # Live mode must fail closed: never fall through to the cached demo.
        return _error(
            f"--ifs is not wired yet (live QEMU runner lands in T-006); "
            f"refusing to silently fall back to --demo for {args.ifs}"
        )
    if not args.demo:
        return _error("plan needs --demo (cached QNX 8.0 fixture) or --ifs <path>")

    html_path = Path(args.html)
    lock_path = Path(args.lock)
    try:
        overwrites = html_path.resolve() == lock_path.resolve() or (
            args.file is not None
            and html_path.resolve() == Path(args.file).resolve()
        )
    except OSError as error:
        return _error(f"cannot resolve --html {html_path}: {error}")
    if overwrites:
        return _error(f"--html {html_path} would overwrite a plan input; pick another path")

    repro = _repro_command(args, argv)
    try:
        result = _demo_result(lock_path, args.demo_unstable, repro, file_filter=args.file)
    except (OSError, ValueError) as error:
        return _error(f"cannot reconcile {args.lock}: {error}")

    # Write first: a failed write must not print an HTML path or an Exit line.
    try:
        _atomic_write_text(html_path, render_html(result, lock_path=args.lock))
    except OSError as error:
        return _error(f"cannot write HTML report {html_path}: {error}")
    print(render_cli(result, report_path=str(html_path)), end="")
    return result.exit_code


def _apply(args: argparse.Namespace) -> int:
    if args.ifs is not None:
        return _error(
            f"--ifs is not wired yet (live QEMU runner lands in T-006); "
            f"refusing to silently fall back to --demo for {args.ifs}"
        )
    if not args.demo:
        return _error("apply needs --demo (cached QNX 8.0 fixture) or --ifs <path>")

    lock_path = Path(args.lock)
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


def _undo(args: argparse.Namespace) -> int:
    try:
        undo_lockfile(Path(args.lock))
    except FileNotFoundError:
        return _error(
            f"no backup at {args.lock}.bak; nothing to undo (run apply first)"
        )
    except OSError as error:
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
    plan.add_argument("--ifs", help="live QNX IFS boot image (wired in T-006)")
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
    apply.add_argument("--ifs", help="live QNX IFS boot image (wired in T-006)")
    apply.add_argument("--demo", action="store_true")
    apply.add_argument("--lock", default=str(DEFAULT_LOCK), help="coverage.lock path")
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
