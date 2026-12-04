"""Canonical Cove data models and deterministic ``coverage.lock`` I/O."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SCHEMA_VERSION = 1
BACKUP_SUFFIX = ".bak"


class UnsupportedSchemaVersion(ValueError):
    """Lockfile declares a schema version this build cannot read."""


@dataclass(frozen=True)
class Harvest:
    mode: Literal["gcov", "pc", "demo"]
    fixture_sha256: str
    lines: dict[str, dict[int, int]]


@dataclass(frozen=True)
class FileLock:
    qnx_only_lines: tuple[int, ...] = ()
    expected: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Lockfile:
    schema_version: int
    fixture_sha256: str
    files: dict[str, FileLock] = field(default_factory=dict)


@dataclass(frozen=True)
class DriftItem:
    drift_class: Literal[
        "newly-uncovered",
        "covered-but-expected-zero",
        "stale",
        "never-hit-qnx-only",
    ]
    file: str
    line: int
    expected: int | None
    observed: int | None
    qnx_only: bool
    source_text: str


@dataclass(frozen=True)
class DivergenceItem:
    file: str
    line: int
    run1: int
    run2: int


@dataclass(frozen=True)
class FileSummary:
    file: str
    covered_lines: int
    total_lines: int
    qnx_only_hit: int
    qnx_only_total: int
    drift_count: int


@dataclass(frozen=True)
class PlanResult:
    verdict: Literal["PASS", "DRIFT", "UNSTABLE"]
    exit_code: Literal[0, 1]
    demo_mode: bool
    run1_total_hits: int
    run2_total_hits: int
    qnx_only_hit: int
    qnx_only_total: int
    qnx_only_lock_hit: int
    divergences: tuple[DivergenceItem, ...]
    drifts: tuple[DriftItem, ...]
    files: tuple[FileSummary, ...]
    repro_command: str
    lock_sha256: str = ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _repo_root(path: Path, *, follow_target: bool = True) -> Path | None:
    """The checkout root owning ``path``: nearest ancestor with a ``.git``.

    ``path`` is resolved first so a caller-relative ``--ifs
    cove-x86_64.ifs`` resolves against the caller's cwd, not the process's
    idea of ``.``; invoking from ``build/`` then still finds the checkout above.
    Resolution also collapses ``..``, so a relative path escaping the checkout
    cannot match its ``.git`` through an unnormalized parent.

    ``follow_target=False`` resolves only the parent: an output symlink stages in
    the checkout holding the link (where ``os.replace`` lands), not its target's.
    """
    parent = path.resolve().parent if follow_target else path.parent.resolve()
    for candidate in (parent, *parent.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _scratch_dir(checkout: Path, scratch: Path | None = None) -> Path:
    """The checkout's validated ``.scratch/``, or a validated dir strictly inside it.

    The one shared rule for every stager (models, runner, symbolizer): the
    ``.scratch`` root may not be a symlink and must resolve to itself, an override
    may not be a symlink and must resolve strictly inside the root. The checkout is
    checked as given: no external probe, so the host temp dir is never consulted.
    """
    checkout = checkout.resolve()
    root = checkout / ".scratch"
    if root.is_symlink():
        raise ValueError(f"staging dir {root} is a symlink outside {checkout}")
    root.mkdir(parents=True, exist_ok=True)
    if root.resolve() != root:
        raise ValueError(f"staging dir {root} resolves outside {checkout}")
    if scratch is None:
        return root
    candidate = Path(scratch)
    if candidate.is_symlink():
        raise ValueError(f"scratch dir {candidate} is a symlink outside {root}")
    resolved = candidate.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError(
            f"scratch dir {candidate} is outside the checkout's .scratch/ ({root})"
        )
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _staging_dir(path: Path, *, require_repo: bool = False) -> Path:
    """Temp files always stage under a validated ``.scratch/``, never beside ``path``.

    ``require_repo`` is for live boots and host tools: a stray ``--ifs`` outside
    any checkout must fail closed rather than grow a ``.scratch`` beside itself.
    """
    root = _repo_root(path, follow_target=require_repo)
    if root is None:
        if require_repo:
            raise ValueError(
                f"cannot stage {path}: no git checkout above it, refusing to "
                "write temp files beside an external path"
            )
        root = path.parent.resolve()
    return _scratch_dir(root)


def _atomic_write(path: Path, data: str | bytes) -> None:
    """Write via a temp file so an interrupted write never truncates ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # shortcut: a different filesystem for .scratch raises EXDEV and propagates; merge them if hit
    _write_staged(path, _staging_dir(path), data)


def _write_staged(path: Path, directory: Path, data: str | bytes) -> None:
    mode, encoding = ("wb", None) if isinstance(data, bytes) else ("w", "utf-8")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, mode, encoding=encoding) as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_lockfile(lock: Lockfile, path: Path) -> None:
    payload = {
        "schema_version": lock.schema_version,
        "fixture_sha256": lock.fixture_sha256,
        "files": {
            file: {
                "qnx_only_lines": sorted(set(entry.qnx_only_lines)),
                "expected": entry.expected,
            }
            for file, entry in lock.files.items()
        },
    }
    _atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_int(value: object) -> bool:
    return type(value) is int


def load_lockfile(path: Path) -> Lockfile:
    return _parse_lockfile_bytes(path.read_bytes())


def _parse_lockfile_bytes(raw: bytes) -> Lockfile:
    payload = json.loads(raw.decode("utf-8"))
    _require(isinstance(payload, dict), "lockfile must be a JSON object")
    _require("schema_version" in payload, "lockfile missing required field 'schema_version'")
    version = payload["schema_version"]
    _require(
        _is_int(version),
        f"schema_version must be an integer, got {version!r}",
    )
    if version != SCHEMA_VERSION:
        raise UnsupportedSchemaVersion(
            f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}"
        )
    _require("fixture_sha256" in payload, "lockfile missing required field 'fixture_sha256'")
    fixture_sha256 = payload["fixture_sha256"]
    _require(
        isinstance(fixture_sha256, str),
        f"fixture_sha256 must be a string, got {fixture_sha256!r}",
    )
    _require("files" in payload, "lockfile missing required field 'files'")
    raw_files = payload["files"]
    _require(isinstance(raw_files, dict), "files must be an object")
    files: dict[str, FileLock] = {}
    for file, entry in raw_files.items():
        _require(isinstance(entry, dict), f"files[{file!r}] must be an object")
        _require(
            "qnx_only_lines" in entry,
            f"files[{file!r}] missing required field 'qnx_only_lines'",
        )
        lines = entry["qnx_only_lines"]
        _require(
            isinstance(lines, list) and all(_is_int(line) for line in lines),
            f"files[{file!r}].qnx_only_lines must be a list of integers",
        )
        for line in lines:
            _require(
                line > 0,
                f"files[{file!r}].qnx_only_lines line {line!r} must be a positive integer",
            )
        _require("expected" in entry, f"files[{file!r}] missing required field 'expected'")
        raw_expected = entry["expected"]
        _require(
            isinstance(raw_expected, dict),
            f"files[{file!r}].expected must be an object",
        )
        expected: dict[int, int] = {}
        for line, hits in raw_expected.items():
            try:
                line_no = int(line)
            except (TypeError, ValueError):
                line_no = None
            _require(
                line_no is not None and str(line_no) == str(line) and line_no > 0,
                f"files[{file!r}].expected key {line!r} must be a positive integer string",
            )
            _require(
                _is_int(hits),
                f"files[{file!r}].expected[{line!r}] must be an integer, got {hits!r}",
            )
            _require(
                hits >= 0,
                f"files[{file!r}].expected[{line!r}] hits must be non-negative, got {hits!r}",
            )
            expected[line_no] = hits
        files[file] = FileLock(
            qnx_only_lines=tuple(sorted(set(lines))), expected=dict(sorted(expected.items()))
        )
    return Lockfile(schema_version=version, fixture_sha256=fixture_sha256, files=files)


def apply_lockfile(
    harvest: Harvest,
    lock_path: Path,
    qnx_only_map: dict[str, set[int]] | None = None,
) -> Path:
    """Promote ``harvest`` to the baseline; return the backup path.

    ``qnx_only_map=None`` preserves the existing lock's ``qnx_only_lines``.
    """
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    try:
        existing_bytes = lock_path.read_bytes()
    except FileNotFoundError:
        existing_bytes = None
    existing = None
    if existing_bytes is not None:
        try:
            existing = _parse_lockfile_bytes(existing_bytes)
        except UnsupportedSchemaVersion:
            raise  # never overwrite a lock a newer build owns
        except ValueError:
            existing = None  # corrupt lock: keep the previous good .bak
    if qnx_only_map is None:
        qnx_only_map = (
            {file: set(entry.qnx_only_lines) for file, entry in existing.files.items()}
            if existing is not None
            else {}
        )
    lock = Lockfile(
        schema_version=SCHEMA_VERSION,
        fixture_sha256=harvest.fixture_sha256,
        files={
            file: FileLock(
                qnx_only_lines=tuple(sorted(qnx_only_map.get(file, set()))),
                expected=dict(sorted(lines.items())),
            )
            for file, lines in harvest.lines.items()
        },
    )
    save_lockfile(lock, lock_path)
    if existing is not None:
        # Only touch the backup once the new lock is in place; a failed write above
        # must leave any prior .bak untouched.
        _atomic_write(backup, existing_bytes)
    return backup


def undo_lockfile(lock_path: Path) -> None:
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    _atomic_write(lock_path, backup.read_bytes())
