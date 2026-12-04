"""Behaviour tests for Cove's canonical models and lockfile apply/undo."""

import dataclasses
import hashlib
import json

import pytest

from cove.models import (
    FileLock,
    Harvest,
    Lockfile,
    apply_lockfile,
    load_lockfile,
    save_lockfile,
    sha256_file,
    undo_lockfile,
)


def _lock() -> Lockfile:
    return Lockfile(
        schema_version=1,
        fixture_sha256="f" * 64,
        files={
            "fixtures/hal_qnx.c": FileLock(
                qnx_only_lines=(42, 43),
                expected={18: 1, 42: 0, 9: 0},
            )
        },
    )


def _write(path, data: bytes) -> None:
    path.write_bytes(data)


def test_sha256_file_matches_hashlib(tmp_path):
    path = tmp_path / "hal_qnx.c"
    _write(path, b"int main(void) { return 0; }\n")

    assert sha256_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()


def test_save_writes_sorted_indented_json(tmp_path):
    path = tmp_path / "coverage.lock"

    save_lockfile(_lock(), path)

    text = path.read_text(encoding="utf-8")
    assert text.index('"expected"') < text.index('"qnx_only_lines"')
    assert text.index('"9"') < text.index('"18"') < text.index('"42"')
    assert json.loads(text)["files"]["fixtures/hal_qnx.c"]["qnx_only_lines"] == [42, 43]


def test_save_is_idempotent_after_load(tmp_path):
    first, second = tmp_path / "a.lock", tmp_path / "b.lock"

    save_lockfile(_lock(), first)
    save_lockfile(load_lockfile(first), second)

    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_lockfile_round_trips_with_integer_line_keys(tmp_path):
    path = tmp_path / "coverage.lock"

    save_lockfile(_lock(), path)
    loaded = load_lockfile(path)

    assert loaded == _lock()
    assert list(loaded.files["fixtures/hal_qnx.c"].expected) == [9, 18, 42]


def test_load_rejects_unknown_schema_version(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, json.dumps({"schema_version": 2, "fixture_sha256": "", "files": {}}).encode())

    with pytest.raises(ValueError, match="schema_version"):
        load_lockfile(path)


def test_apply_backs_up_existing_lock_then_writes_baseline(tmp_path):
    path = tmp_path / "coverage.lock"
    original = b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}'
    _write(path, original)
    harvest = Harvest(
        mode="pc",
        fixture_sha256="a" * 64,
        lines={"fixtures/hal_qnx.c": {42: 1, 18: 0}},
    )

    backup = apply_lockfile(harvest, {"fixtures/hal_qnx.c": {44, 42}}, path)

    assert backup == path.with_name("coverage.lock.bak")
    assert backup.read_bytes() == original
    assert load_lockfile(path) == Lockfile(
        schema_version=1,
        fixture_sha256="a" * 64,
        files={
            "fixtures/hal_qnx.c": FileLock(
                qnx_only_lines=(42, 44),
                expected={18: 0, 42: 1},
            )
        },
    )


def test_apply_without_existing_lock_writes_it_and_skips_backup(tmp_path):
    path = tmp_path / "coverage.lock"
    harvest = Harvest(mode="demo", fixture_sha256="b" * 64, lines={"a.c": {1: 0}})

    apply_lockfile(harvest, {}, path)

    assert load_lockfile(path).files == {"a.c": FileLock(qnx_only_lines=(), expected={1: 0})}
    assert not path.with_name("coverage.lock.bak").exists()


def test_undo_restores_prior_baseline_and_keeps_backup(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}')
    apply_lockfile(
        Harvest(mode="pc", fixture_sha256="c" * 64, lines={"a.c": {1: 1}}), {}, path
    )

    undo_lockfile(path)

    assert load_lockfile(path).fixture_sha256 == "old"
    assert path.with_name("coverage.lock.bak").exists()


def test_undo_without_backup_raises_file_not_found(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, b"{}")

    with pytest.raises(FileNotFoundError, match="coverage.lock.bak"):
        undo_lockfile(path)


def test_models_are_frozen():
    lock = _lock()

    with pytest.raises(dataclasses.FrozenInstanceError):
        lock.schema_version = 2
