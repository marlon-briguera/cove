"""Behaviour tests for Cove's canonical models and lockfile apply/undo."""

import dataclasses
import errno
import hashlib
import json
import os
from pathlib import Path

import pytest

from cove.models import (
    FileLock,
    Harvest,
    Lockfile,
    PlanResult,
    _staging_dir,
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


def test_pytest_temp_files_stay_in_repo_scratch(tmp_path, request):
    scratch = Path(request.config.rootpath).resolve() / ".scratch"

    assert scratch in tmp_path.resolve().parents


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


def test_save_sorts_and_dedupes_unsorted_qnx_only_lines(tmp_path):
    path = tmp_path / "coverage.lock"
    lock = Lockfile(
        schema_version=1,
        fixture_sha256="f" * 64,
        files={"a.c": FileLock(qnx_only_lines=(44, 42, 42), expected={9: 0, 1: 0})},
    )

    save_lockfile(lock, path)

    assert json.loads(path.read_text(encoding="utf-8"))["files"]["a.c"]["qnx_only_lines"] == [42, 44]
    assert load_lockfile(path).files["a.c"] == FileLock(
        qnx_only_lines=(42, 44), expected={1: 0, 9: 0}
    )


def test_interrupted_write_leaves_lockfile_and_backup_intact(tmp_path, monkeypatch):
    path = tmp_path / "coverage.lock"
    _write(path, b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}')
    apply_lockfile(Harvest(mode="pc", fixture_sha256="a" * 64, lines={"a.c": {1: 1}}), path)
    backup = path.with_name("coverage.lock.bak")
    lock_before = path.read_bytes()
    backup_before = backup.read_bytes()

    real_replace = os.replace
    calls = 0

    def flaky(src, dst, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError("disk full")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr("cove.models.os.replace", flaky)

    with pytest.raises(OSError, match="disk full"):
        apply_lockfile(Harvest(mode="pc", fixture_sha256="b" * 64, lines={"a.c": {2: 0}}), path)

    assert path.read_bytes() == lock_before
    assert backup.read_bytes() == backup_before
    assert list(tmp_path.glob(".*.tmp")) == []


def test_apply_keeps_good_backup_when_existing_lock_is_corrupt(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}')
    apply_lockfile(Harvest(mode="pc", fixture_sha256="a" * 64, lines={"a.c": {1: 1}}), path)
    backup = path.with_name("coverage.lock.bak")
    backup_before = backup.read_bytes()
    _write(path, b'{"schema_version": 1, "fixture_sha256": "new", "files": {')

    apply_lockfile(Harvest(mode="pc", fixture_sha256="b" * 64, lines={"a.c": {2: 0}}), path)

    assert backup.read_bytes() == backup_before
    assert load_lockfile(path).fixture_sha256 == "b" * 64


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"fixture_sha256": "", "files": {}}, "schema_version"),
        ({"schema_version": True, "fixture_sha256": "", "files": {}}, "schema_version"),
        ({"schema_version": 1, "files": {}}, "fixture_sha256"),
        ({"schema_version": 1, "fixture_sha256": 1, "files": {}}, "fixture_sha256"),
        ({"schema_version": 1, "fixture_sha256": "", "files": None}, "files"),
        ({"schema_version": 1, "fixture_sha256": "", "files": {"a.c": {}}}, "qnx_only_lines"),
        (
            {"schema_version": 1, "fixture_sha256": "", "files": {"a.c": {"qnx_only_lines": []}}},
            "expected",
        ),
        (
            {
                "schema_version": 1,
                "fixture_sha256": "",
                "files": {"a.c": {"qnx_only_lines": [True], "expected": {}}},
            },
            "qnx_only_lines",
        ),
        (
            {
                "schema_version": 1,
                "fixture_sha256": "",
                "files": {"a.c": {"qnx_only_lines": [], "expected": {"1": True}}},
            },
            "expected",
        ),
        (
            {
                "schema_version": 1,
                "fixture_sha256": "",
                "files": {"a.c": {"qnx_only_lines": [], "expected": {"1": "1"}}},
            },
            "expected",
        ),
        (
            {
                "schema_version": 1,
                "fixture_sha256": "",
                "files": {"a.c": {"qnx_only_lines": [], "expected": {"x": 1}}},
            },
            "expected",
        ),
    ],
)
def test_load_rejects_malformed_lockfiles(tmp_path, payload, match):
    path = tmp_path / "coverage.lock"
    _write(path, json.dumps(payload).encode())

    with pytest.raises(ValueError, match=match):
        load_lockfile(path)


def test_load_rejects_unknown_schema_version(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, json.dumps({"schema_version": 2, "fixture_sha256": "", "files": {}}).encode())

    with pytest.raises(ValueError, match="schema_version"):
        load_lockfile(path)


def test_plan_result_defaults_lock_sha256(tmp_path):
    result = PlanResult(
        verdict="PASS",
        exit_code=0,
        demo_mode=False,
        run1_total_hits=1,
        run2_total_hits=1,
        qnx_only_hit=0,
        qnx_only_total=0,
        qnx_only_lock_hit=0,
        divergences=(),
        drifts=(),
        files=(),
        repro_command="cove plan",
    )

    assert result.lock_sha256 == ""


def test_apply_backs_up_existing_lock_then_writes_baseline(tmp_path):
    path = tmp_path / "coverage.lock"
    original = b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}'
    _write(path, original)
    harvest = Harvest(
        mode="pc",
        fixture_sha256="a" * 64,
        lines={"fixtures/hal_qnx.c": {42: 1, 18: 0}},
    )

    backup = apply_lockfile(harvest, path, {"fixtures/hal_qnx.c": {44, 42}})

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


def test_apply_without_qnx_only_map_preserves_existing_lines(tmp_path):
    path = tmp_path / "coverage.lock"
    apply_lockfile(
        Harvest(mode="pc", fixture_sha256="a" * 64, lines={"a.c": {1: 1}}),
        path,
        {"a.c": {7, 5}},
    )

    apply_lockfile(Harvest(mode="pc", fixture_sha256="b" * 64, lines={"a.c": {1: 0}}), path)

    assert load_lockfile(path).files["a.c"] == FileLock(qnx_only_lines=(5, 7), expected={1: 0})


def test_apply_without_existing_lock_writes_it_and_skips_backup(tmp_path):
    path = tmp_path / "coverage.lock"
    harvest = Harvest(mode="demo", fixture_sha256="b" * 64, lines={"a.c": {1: 0}})

    apply_lockfile(harvest, path)

    assert load_lockfile(path).files == {"a.c": FileLock(qnx_only_lines=(), expected={1: 0})}
    assert not path.with_name("coverage.lock.bak").exists()


def test_undo_restores_prior_baseline_and_keeps_backup(tmp_path):
    path = tmp_path / "coverage.lock"
    _write(path, b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}')
    apply_lockfile(Harvest(mode="pc", fixture_sha256="c" * 64, lines={"a.c": {1: 1}}), path)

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


def test_apply_rolls_back_backup_when_second_replace_fails(tmp_path, monkeypatch):
    path = tmp_path / "coverage.lock"
    backup = path.with_name("coverage.lock.bak")
    previous_bak = b'{"schema_version": 1, "fixture_sha256": "first", "files": {}}'
    lock_before = b'{"schema_version": 1, "fixture_sha256": "second", "files": {}}'
    _write(path, lock_before)
    _write(backup, previous_bak)

    real_replace = os.replace
    calls = 0

    def flaky(src, dst, *args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk full")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr("cove.models.os.replace", flaky)

    with pytest.raises(OSError, match="disk full"):
        apply_lockfile(Harvest(mode="pc", fixture_sha256="a" * 64, lines={"a.c": {1: 1}}), path)

    assert backup.read_bytes() == previous_bak
    assert path.read_bytes() == lock_before


def test_undo_failure_does_not_truncate_lockfile(tmp_path, monkeypatch):
    path = tmp_path / "coverage.lock"
    _write(path, b'{"schema_version": 1, "fixture_sha256": "old", "files": {}}')
    apply_lockfile(Harvest(mode="pc", fixture_sha256="c" * 64, lines={"a.c": {1: 1}}), path)
    lock_before = path.read_bytes()

    def broken_replace(src, dst, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("cove.models.os.replace", broken_replace)

    with pytest.raises(OSError, match="disk full"):
        undo_lockfile(path)

    assert path.read_bytes() == lock_before


def test_apply_refuses_unsupported_schema_without_touching_bytes(tmp_path):
    path = tmp_path / "coverage.lock"
    original = b'{"schema_version": 2, "fixture_sha256": "future", "files": {}}'
    _write(path, original)

    with pytest.raises(ValueError, match="schema_version"):
        apply_lockfile(Harvest(mode="pc", fixture_sha256="a" * 64, lines={"a.c": {1: 1}}), path)

    assert path.read_bytes() == original
    assert not path.with_name("coverage.lock.bak").exists()


def test_load_rejects_zero_and_negative_qnx_only_lines(tmp_path):
    path = tmp_path / "coverage.lock"
    payload = {
        "schema_version": 1,
        "fixture_sha256": "",
        "files": {"a.c": {"qnx_only_lines": [0, 4], "expected": {}}},
    }
    _write(path, json.dumps(payload).encode())

    with pytest.raises(ValueError, match=r"files\['a.c'\]\.qnx_only_lines.*line 0"):
        load_lockfile(path)


def test_load_rejects_zero_expected_line(tmp_path):
    path = tmp_path / "coverage.lock"
    payload = {
        "schema_version": 1,
        "fixture_sha256": "",
        "files": {"a.c": {"qnx_only_lines": [], "expected": {"0": 1}}},
    }
    _write(path, json.dumps(payload).encode())

    with pytest.raises(ValueError, match=r"files\['a.c'\]\.expected key '0'.*positive"):
        load_lockfile(path)


def test_load_rejects_negative_hit_count(tmp_path):
    path = tmp_path / "coverage.lock"
    payload = {
        "schema_version": 1,
        "fixture_sha256": "",
        "files": {"a.c": {"qnx_only_lines": [], "expected": {"7": -1}}},
    }
    _write(path, json.dumps(payload).encode())

    with pytest.raises(ValueError, match=r"files\['a.c'\]\.expected\['7'\] hits.*non-negative"):
        load_lockfile(path)


def test_staging_dir_for_repo_root_lockfile_uses_repo_scratch(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    path = repo / "coverage.lock"

    staging = _staging_dir(path)

    assert staging == repo / ".scratch"
    assert staging.is_dir()


def test_save_in_repo_root_leaves_no_temp_file_in_root(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    path = repo / "coverage.lock"

    save_lockfile(_lock(), path)

    assert path.exists()
    assert list(repo.glob(".*.tmp")) == []
    assert list((repo / ".scratch").glob(".*.tmp")) == []


def test_atomic_write_retries_beside_target_on_exdev(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    path = repo / "coverage.lock"
    real_replace = os.replace
    attempts = []
    repo_scratch = str(repo / ".scratch")

    def cross_device(src, dst, *args, **kwargs):
        attempts.append(str(src))
        if str(src).startswith(repo_scratch):
            raise OSError(errno.EXDEV, "cross-device link")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr("cove.models.os.replace", cross_device)

    save_lockfile(_lock(), path)

    assert len(attempts) == 2
    assert load_lockfile(path) == _lock()
    assert list(repo.glob(".*.tmp")) == []
