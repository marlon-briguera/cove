"""QNX SDP host symbolizer: one frame -> one canonical :class:`Harvest`.

Two backends:
  - ``gcov``: ``ntox86_64-gcov`` over the binary's ``.gcno`` notes plus the
    ``.gcda`` blob carried in the frame. Both are staged inside ``.scratch/``
    (never ``/tmp``) because gcov writes its ``.gcov`` text next to its input.
  - ``pc``: ``ntox86_64-addr2line`` resolves collected call-site PCs against
    the ELF binary.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from cove.framing import FramePayload
from cove.models import Harvest, _repo_root, _scratch_dir, sha256_file
from cove.runner import RunnerError
from cove.scanner import scan_executable_lines

QNX_SDP = Path("/home/pancho/qnx800")
_HOST_GLOB = ("host", "*", "*", "usr", "bin")

# A gcov row: "<count>:<line>:<source>"; `-` marks a non-executable line.
_GCOV_ROW = re.compile(r"^\s*([^:]+):\s*(\d+):")
# Source paths are stored in .gcno as plain strings; only .c/.h matter.
_STR = re.compile(rb"[\x20-\x7e]{1,512}?\.(?:c|h)")
_COUNT = re.compile(r"^(\d+(?:\.\d+)?)([kMG]?)\*?$")
_SUFFIX = {"k": 1_000, "M": 1_000_000, "G": 1_000_000_000}
# addr2line >= 2.30 appends " (discriminator N)" to a location.
_LOCATION = re.compile(r"^(?P<file>.+?):(?P<line>\d+)(?:\s+\(discriminator\s+\d+\))?$")
_TOOL_TIMEOUT_S = 60


def _default_sdp() -> Path | None:
    """``QNX_SDP`` from the environment, defaulting only when it is unset.

    An explicitly blank ``QNX_SDP`` names no SDK at all (``None``): it is never
    silently read as the default SDP or as the current directory.
    """
    value = os.environ.get("QNX_SDP")
    if value is None:
        return QNX_SDP
    # strip() only decides whether the value is blank; the path keeps the raw
    # text so 'QNX_SDP=/sdk ' cannot silently match '/sdk'.
    return Path(value) if value.strip() else None


def find_tool(name: str, *, sdp: Path | None = None) -> str | None:
    """Locate a QNX host tool on ``PATH`` or in the SDP's ``host/*/*/usr/bin``.

    The result is absolute: host tools run with cwd=.scratch/, so a relative
    ``PATH`` entry such as ``bin`` would otherwise resolve inside the staging dir.
    """
    found = shutil.which(name)
    if found is not None:
        # absolute(), not abspath(): abspath lexically collapses 'bin/..' even
        # when 'bin' is a symlink, which would miss the real tool.
        return str(Path(found).absolute())
    directory = sdp if sdp is not None else _default_sdp()
    if directory is None:
        return None
    for candidate in sorted(directory.glob("/".join(_HOST_GLOB) + f"/{name}")):
        if candidate.is_file():
            return str(Path(candidate).absolute())
    return None


def _tool(name: str, override: str | Path | None) -> str:
    if override is not None:
        # A host tool runs with cwd=.scratch/, so a caller-relative path such as
        # ``./fake-addr2line`` or ``bin/tool`` must be resolved against the
        # caller's cwd here. A bare name is a PATH lookup, made absolute.
        text = os.fspath(override)
        if os.sep in text:
            return str(Path(text).absolute())
        found = shutil.which(text)
        if found is None:
            # Fail closed: a relative PATH entry such as '../bin' could resolve
            # from .scratch/ instead of the caller's cwd, so never hand a bare
            # name to the child.
            raise RunnerError(
                "ERR_TOOL_NOT_FOUND",
                f"{text} not found on the caller's PATH",
            )
        return str(Path(found).absolute())
    found = find_tool(name)
    if found is None:
        directory = _default_sdp()
        where = (
            f"{directory}/host/*/*/usr/bin"
            if directory is not None
            else "an SDP (QNX_SDP is set but blank)"
        )
        raise ValueError(f"{name} not found on PATH or under {where}")
    return found


def _count(token: str) -> int | None:
    """Hits for one gcov count column, or None when the line is not executable."""
    token = token.strip()
    if token == "-":
        return None
    if token.startswith(("#", "=")):
        return 0
    match = _COUNT.match(token)
    if match is None:
        return 0
    return int(round(float(match.group(1)) * _SUFFIX.get(match.group(2), 1)))


def _gcno_comp_dir(gcno: Path) -> Path | None:
    """The DW_AT_comp_dir .gcno records first, or None when it cannot be read.

    .gcno starts with magic, version and stamp (12 bytes) then a run of
    ``u32 length + bytes`` strings; the first absolute one is the compile dir
    (the notes also carry an empty string first on gcc 12).
    """
    try:
        data = gcno.read_bytes()
    except OSError:  # pragma: no cover - caller already checked is_file()
        return None
    offset = 12
    for _ in range(4):
        if offset + 4 > len(data):
            return None
        length = int.from_bytes(data[offset : offset + 4], "little")
        if length > 4096 or offset + 4 + length > len(data):
            return None
        text = data[offset + 4 : offset + 4 + length].decode(
            "utf-8", "replace"
        ).rstrip("\x00")
        if text.startswith("/"):
            return Path(text)
        offset += 4 + length
    return None


def _checked_scratch(target: Path, scratch: Path | None = None) -> Path:
    """Resolve the checkout owning ``target`` and delegate to the shared validator."""
    # ``target`` is normally the checkout root itself; only fall back to an
    # ancestor search when it is a nested path inside the checkout.
    checkout = target if (target / ".git").exists() else _repo_root(target)
    if checkout is None:
        raise ValueError(
            f"cannot stage {target}: no git checkout above it, refusing to "
            "write temp files beside an external path"
        )
    return _scratch_dir(checkout, scratch)


def _repo_relative(
    path: str, source_root: Path, comp_dir: Path | None = None
) -> str | None:
    """Resolve a compiler/addr2line recorded path inside ``source_root``, or None.

    A recorded path is only trustworthy once it resolves (through any symlinks)
    inside the repo and names an existing file. A relative path is resolved
    against the recorded compilation directory when there is one, and only when
    that candidate stays inside the repo is a missing file retried at the repo
    root (gcov prints ``Source:`` relative to its own staging cwd). A comp_dir
    escape is rejected outright, never remapped onto a same-named repo file.
    There is no basename fallback, because guessing would remap an external
    path onto an unrelated repo file.
    """
    cleaned = path.strip()
    if not cleaned:
        return None
    root = source_root.resolve()
    recorded = Path(cleaned)
    if recorded.is_absolute():
        candidates = (recorded,)
    elif comp_dir is None:
        candidates = (root / recorded,)
    else:
        primary = comp_dir / recorded
        if not primary.resolve().is_relative_to(root):
            return None  # comp_dir is authoritative; do not fall back
        candidates = (primary, root / recorded)
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except (OSError, RuntimeError):  # missing, symlink loop, escaping link
            continue
        if resolved.is_relative_to(root) and resolved.is_file():
            return resolved.relative_to(root).as_posix()
    return None


def _source_paths(gcno: Path) -> list[str]:
    """Every ``.c``/``.h`` string recorded in the notes file, de-duplicated."""
    seen: dict[str, None] = {}
    for match in _STR.findall(gcno.read_bytes()):
        seen.setdefault(match.decode("ascii"), None)
    return list(seen)


def _stage_sources(
    gcno: Path,
    obj_dir: Path,
    stage: Path,
    source_root: Path,
    comp_dir: Path | None,
) -> None:
    """Copy each recorded source where gcov's relative ``Source:`` will find it.

    gcov resolves ``Source:`` against its own CWD, so the file is reproduced at
    that relative path *inside* the staging dir; anything escaping it is skipped.
    """
    root = stage.resolve()
    for recorded in _source_paths(gcno):
        relative = _repo_relative(recorded, source_root, comp_dir)
        if relative is None:
            continue
        destination = Path(os.path.normpath(obj_dir / recorded.strip()))
        if not destination.resolve().is_relative_to(root):
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_root / relative, destination)


def _executable_lines(source_texts: dict[int, str]) -> set[int]:
    """Lines of gcov's own annotated body that the scanner calls code.

    gcov counts a closing brace of a function; the scanner excludes braces, so a
    harvest that kept them would promote a stale line on the very next ``apply``.
    The body carries its own source text, so the filter can never follow a
    same-named file elsewhere.
    """
    text = "\n".join(
        source_texts.get(line, "") for line in range(1, max(source_texts) + 1)
    )
    return scan_executable_lines(text)


def _parse_gcov(
    text: str, source_root: Path, comp_dir: Path | None = None
) -> dict[str, dict[int, int]]:
    """Turn gcov's ``.gcov`` body into sorted canonical line counts."""
    sources: dict[str, dict[int, str]] = {}
    counts: dict[str, dict[int, int]] = {}
    current: str | None = None
    for raw in text.splitlines():
        match = _GCOV_ROW.match(raw)
        if match is None:
            continue
        number = int(match.group(2))
        if number == 0:  # "Source:", "Graph:", "Data:", "Runs:" annotations
            path = raw.split(":", 2)[2].strip()
            if path.startswith("Source:"):
                current = _repo_relative(
                    path.removeprefix("Source:"), source_root, comp_dir
                )
            continue
        if current is None:
            continue
        # The annotated body reproduces the source line verbatim, colons included.
        sources.setdefault(current, {})[number] = raw.split(":", 2)[2]
        hits = _count(match.group(1))
        if hits is not None:
            counts.setdefault(current, {})[number] = hits
    lines: dict[str, dict[int, int]] = {}
    for file, hits_by_line in counts.items():
        executable = _executable_lines(sources[file])
        kept = {
            line: hits for line, hits in hits_by_line.items() if line in executable
        }
        # An empty file entry is not a harvest: omit it so an all-filtered body
        # leaves {} and fails closed as ERR_GCOV instead of masquerading as data.
        if kept:
            lines[file] = kept
    return {file: dict(sorted(entry.items())) for file, entry in sorted(lines.items())}


def _fixture_digest(lines: dict[str, dict[int, int]], source_root: Path) -> str:
    """The hash a harvested source set stands for (single file: its own hash)."""
    if len(lines) == 1:
        (only,) = lines
        return sha256_file(source_root / only)
    digest = hashlib.sha256()
    for file in sorted(lines):
        digest.update(f"{file}:{sha256_file(source_root / file)}\n".encode())
    return digest.hexdigest()


def _entered_stage(path: Path) -> Path:
    """Seam for tests: called with the staging dir just before gcov runs."""
    return path


def _run_tool(argv: list[str], *, cwd: Path, tool: str) -> subprocess.CompletedProcess[str]:
    """Run a QNX host tool, mapping a hang onto the runner's exit-2 contract."""
    try:
        return subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_TOOL_TIMEOUT_S,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        raise RunnerError(
            "ERR_TOOL_TIMEOUT",
            f"{tool} did not finish within {_TOOL_TIMEOUT_S}s",
        ) from None


def _gcov_harvest(
    frame: FramePayload,
    gcno: Path,
    source_root: Path,
    gcov: str,
    stage: Path,
) -> Harvest:
    comp_dir = _gcno_comp_dir(gcno)
    obj_dir = stage / "obj"
    obj_dir.mkdir(parents=True)
    shutil.copyfile(gcno, obj_dir / gcno.name)
    (obj_dir / (gcno.stem + ".gcda")).write_bytes(frame.payload)
    _stage_sources(gcno, obj_dir, stage, source_root, comp_dir)

    _entered_stage(stage)
    result = _run_tool(
        [gcov, "-t", "-o", gcno.name, gcno.name], cwd=obj_dir, tool=gcov
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RunnerError(
            "ERR_GCOV",
            f"{gcov} failed on {gcno.name}"
            + (f": {detail[-1]}" if detail else ""),
            tuple(detail[-15:]),
        )

    lines = _parse_gcov(result.stdout, source_root, comp_dir)
    if not lines:
        raise RunnerError(
            "ERR_GCOV",
            f"{gcov} produced no instrumented lines for {gcno.name}",
            tuple(result.stdout.splitlines()[-15:]),
        )
    return Harvest(
        mode="gcov",
        fixture_sha256=_fixture_digest(lines, source_root),
        lines=lines,
    )


def _pc_location(raw: str) -> tuple[str, int] | None:
    """``file:line`` (optionally with a discriminator suffix), or None."""
    location = raw.strip()
    if not location or location.startswith("??"):
        return None
    match = _LOCATION.match(location)
    if match is None or int(match.group("line")) == 0:
        return None
    return match.group("file"), int(match.group("line"))


def _pc_harvest(
    frame: FramePayload,
    elf: Path,
    source_root: Path,
    addr2line: str,
    cwd: Path,
) -> Harvest:
    size = 8
    if not frame.payload or len(frame.payload) % size:
        raise ValueError(
            f"pc payload must be a whole number of {size}-byte PCs, "
            f"got {len(frame.payload)} bytes"
        )
    pcs = [
        int.from_bytes(frame.payload[offset : offset + size], "little")
        for offset in range(0, len(frame.payload), size)
    ]
    result = _run_tool(
        [addr2line, "-f", "-C", "-e", str(elf), *(f"0x{pc:x}" for pc in pcs)],
        cwd=cwd,
        tool=addr2line,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RunnerError(
            "ERR_ADDR2LINE",
            f"{addr2line} failed on {elf.name}"
            + (f": {detail[-1]}" if detail else ""),
            tuple(detail[-15:]),
        )

    lines: dict[str, dict[int, int]] = {}
    output = result.stdout.split("\n")
    if output and output[-1] == "":
        output.pop()  # the trailing newline is not an answer for a PC
    if len(output) != 2 * len(pcs):
        # Excess pairs are as untrustworthy as missing ones: a tool that answers
        # more PCs than were sent is not answering this harvest.
        raise RunnerError(
            "ERR_ADDR2LINE",
            f"{addr2line} returned {len(output)} lines for {len(pcs)} PCs "
            f"in {elf.name}",
            tuple(output[-15:]),
        )
    unresolved: list[int] = []
    for index, pc in enumerate(pcs):
        location = _pc_location(output[2 * index + 1])
        if location is None:
            unresolved.append(pc)
            continue
        file, line = location
        relative = _repo_relative(file, source_root)
        if relative is None:
            raise ValueError(
                f"addr2line reported a path outside {source_root}: {file}"
            )
        counts = lines.setdefault(relative, {})
        counts[line] = counts.get(line, 0) + 1

    if unresolved:
        # A partial PC harvest would silently under-report coverage.
        raise RunnerError(
            "ERR_ADDR2LINE",
            f"{len(unresolved)} of {len(pcs)} PCs in {elf.name} did not resolve "
            f"to a source line (e.g. 0x{unresolved[0]:x}); refusing a partial harvest",
            tuple(output[-15:]),
        )
    return Harvest(
        mode="pc",
        fixture_sha256=_fixture_digest(lines, source_root),
        lines={file: dict(sorted(counts.items())) for file, counts in sorted(lines.items())},
    )


def symbolize_frame(
    frame: FramePayload,
    *,
    mode: str,
    source_root: Path,
    gcno: Path | None = None,
    elf: Path | None = None,
    gcov: str | None = None,
    addr2line: str | None = None,
    scratch: Path | None = None,
) -> Harvest:
    """Symbolize one verified frame; never returns a partial harvest."""
    if mode not in ("gcov", "pc"):
        raise ValueError(f"unsupported mode {mode!r}; expected 'gcov' or 'pc'")
    if mode != frame.mode:
        raise ValueError(f"mode {mode!r} does not match frame mode {frame.mode!r}")
    root = Path(source_root).resolve()

    if mode == "gcov":
        if gcno is None:
            raise ValueError("gcov symbolization needs the .gcno notes file")
        notes = Path(gcno)
        if not notes.is_file():
            raise ValueError(f"gcno notes not found: {notes}")
        # Stage inside the checkout's validated .scratch/, never next to an
        # external path and never in the host temp dir.
        base = _checked_scratch(root, scratch)
        stage = Path(tempfile.mkdtemp(prefix="gcov-", dir=base))
        try:
            return _gcov_harvest(frame, notes, root, _tool("ntox86_64-gcov", gcov), stage)
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    if mode == "pc":
        if elf is None:
            raise ValueError("pc symbolization needs the ELF binary")
        binary = Path(elf)
        if not binary.is_file():
            raise ValueError(f"ELF binary not found: {binary}")
        return _pc_harvest(
            frame,
            binary.resolve(),
            root,
            _tool("ntox86_64-addr2line", addr2line),
            _checked_scratch(root, scratch),
        )

    raise ValueError(f"unsupported mode {mode!r}; expected 'gcov' or 'pc'")
