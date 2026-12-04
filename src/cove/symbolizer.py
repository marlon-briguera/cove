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
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from cove.framing import FramePayload
from cove.models import Harvest, sha256_file
from cove.runner import RunnerError

QNX_SDP = Path("/home/pancho/qnx800")
_HOST_GLOB = ("host", "*", "*", "usr", "bin")

# A gcov row: "<count>:<line>:<source>"; `-` marks a non-executable line.
_GCOV_ROW = re.compile(r"^\s*([^:]+):\s*(\d+):")
# Source paths are stored in .gcno as plain strings; only .c/.h matter.
_STR = re.compile(rb"[\x20-\x7e]{1,512}?\.(?:c|h)")
_COUNT = re.compile(r"^(\d+(?:\.\d+)?)([kMG]?)\*?$")
_SUFFIX = {"k": 1_000, "M": 1_000_000, "G": 1_000_000_000}


def find_tool(name: str, *, sdp: Path = QNX_SDP) -> str | None:
    """Locate a QNX host tool on ``PATH`` or in the SDP's ``host/*/*/usr/bin``."""
    found = shutil.which(name)
    if found is not None:
        return found
    for candidate in sorted(sdp.glob("/".join(_HOST_GLOB) + f"/{name}")):
        if candidate.is_file():
            return str(candidate)
    return None


def _tool(name: str, override: str | None) -> str:
    if override is not None:
        return override
    found = find_tool(name)
    if found is None:
        raise ValueError(
            f"{name} not found on PATH or under {QNX_SDP}/host/*/*/usr/bin"
        )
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


def _repo_relative(path: str, source_root: Path) -> str | None:
    """Map a compiler/addr2line recorded path onto a repo-relative key, or None."""
    cleaned = path.strip()
    root = source_root.resolve()
    # .gcno stores whatever the compiler was told: "../fixtures/x.c", "./x.c".
    while cleaned.startswith(("../", "./")):
        cleaned = cleaned[3:] if cleaned.startswith("../") else cleaned[2:]
    candidate = Path(cleaned)
    if not candidate.is_absolute():
        candidate = root / cleaned
    try:
        candidate = candidate.resolve()
    except OSError:  # pragma: no cover - unresolvable symlink loops
        return None
    if candidate.is_file():
        try:
            return candidate.relative_to(root).as_posix()
        except ValueError:
            return None  # absolute path that escapes the source root
    # Last resort: unique basename match anywhere in the tree.
    matches = [
        found.relative_to(root).as_posix()
        for found in root.rglob(candidate.name)
        if found.is_file()
    ]
    return matches[0] if len(matches) == 1 else None


def _source_paths(gcno: Path) -> list[str]:
    """Every ``.c``/``.h`` string recorded in the notes file, de-duplicated."""
    seen: dict[str, None] = {}
    for match in _STR.findall(gcno.read_bytes()):
        seen.setdefault(match.decode("ascii"), None)
    return list(seen)


def _stage_sources(gcno: Path, obj_dir: Path, stage: Path, source_root: Path) -> None:
    """Copy each recorded source where gcov's relative ``Source:`` will find it.

    gcov resolves ``Source:`` against its own CWD, so the file is reproduced at
    that relative path *inside* the staging dir; anything escaping it is skipped.
    """
    root = stage.resolve()
    for recorded in _source_paths(gcno):
        relative = _repo_relative(recorded, source_root)
        if relative is None:
            continue
        destination = (obj_dir / recorded.strip()).resolve()
        if not destination.is_relative_to(root):
            destination = (obj_dir / Path(relative).name).resolve()
        if not destination.is_relative_to(root):
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_root / relative, destination)


def _parse_gcov(text: str, source_root: Path) -> dict[str, dict[int, int]]:
    """Turn gcov's ``.gcov`` body into sorted canonical line counts."""
    lines: dict[str, dict[int, int]] = {}
    current: str | None = None
    for raw in text.splitlines():
        match = _GCOV_ROW.match(raw)
        if match is None:
            continue
        number = int(match.group(2))
        if number == 0:  # "Source:", "Graph:", "Data:", "Runs:" annotations
            path = raw.split(":", 2)[2].strip()
            if path.startswith("Source:"):
                current = _repo_relative(path.removeprefix("Source:"), source_root)
            continue
        hits = _count(match.group(1))
        if hits is None or current is None:
            continue
        lines.setdefault(current, {})[number] = hits
    return {file: dict(sorted(counts.items())) for file, counts in sorted(lines.items())}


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


def _gcov_harvest(
    frame: FramePayload,
    gcno: Path,
    source_root: Path,
    gcov: str,
    stage: Path,
) -> Harvest:
    obj_dir = stage / "obj"
    obj_dir.mkdir(parents=True)
    shutil.copyfile(gcno, obj_dir / gcno.name)
    (obj_dir / (gcno.stem + ".gcda")).write_bytes(frame.payload)
    _stage_sources(gcno, obj_dir, stage, source_root)

    _entered_stage(stage)
    result = subprocess.run(
        [gcov, "-t", "-o", gcno.name, gcno.name],
        cwd=obj_dir,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        shell=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RunnerError(
            "ERR_GCOV",
            f"{gcov} failed on {gcno.name}"
            + (f": {detail[-1]}" if detail else ""),
            tuple(detail[-15:]),
        )

    lines = _parse_gcov(result.stdout, source_root)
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


def _pc_harvest(
    frame: FramePayload,
    elf: Path,
    source_root: Path,
    addr2line: str,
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
    result = subprocess.run(
        [addr2line, "-f", "-C", "-e", str(elf), *(f"0x{pc:x}" for pc in pcs)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        shell=False,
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
    output = result.stdout.splitlines()
    for index in range(0, len(output) - 1, 2):  # function name, then file:line
        location = output[index + 1].strip()
        if location in {"", "??:0", "??:?"} or location.startswith("??"):
            continue
        file, _, line = location.rpartition(":")
        if not file or not line.isdigit() or int(line) == 0:
            continue
        relative = _repo_relative(file, source_root)
        if relative is None:
            raise ValueError(f"addr2line reported a path outside {source_root}: {file}")
        counts = lines.setdefault(relative, {})
        counts[int(line)] = counts.get(int(line), 0) + 1

    if not lines:
        raise RunnerError(
            "ERR_ADDR2LINE",
            f"no PC in the harvest resolved to a source line in {elf.name}",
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
        base = Path(scratch) if scratch is not None else root / ".scratch"
        base.mkdir(parents=True, exist_ok=True)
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
        return _pc_harvest(frame, binary, root, _tool("ntox86_64-addr2line", addr2line))

    raise ValueError(f"unsupported mode {mode!r}; expected 'gcov' or 'pc'")
