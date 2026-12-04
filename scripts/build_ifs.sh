#!/usr/bin/env bash
# Build Cove's QNX 8.0 x86_64 IFS from the QNX SDP at /home/pancho/qnx800.
#
# Produces:
#   build/coverage_resmgr    native /dev/coverage server
#   build/hal_qnx.elf        fixture binary (T-003 fixture if present, else spike)
#   build/hal_qnx.gcno       gcov notes for the fixture
#   build/cove-x86_64.ifs    bootable image filesystem
#
# No QNX license files are copied or committed. No guest disk writes.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A QNX_SDP set to '' means "blank", not "use the default": only an unset one
# gets /home/pancho/qnx800. The regular-file check below rejects blank too.
QNX_SDP="${QNX_SDP-/home/pancho/qnx800}"

if [ -z "${QNX_SDP//[[:space:]]/}" ] || [ ! -f "$QNX_SDP/qnxsdp-env.sh" ]; then
    echo "build_ifs.sh: QNX SDP not found at ${QNX_SDP:-<empty>}" \
         "(qnxsdp-env.sh must be a regular file)" >&2
    exit 1
fi

# Callers may pin every intermediate inside their own per-run scratch dir; the
# default is the checkout's .scratch/. A symlink anywhere on the path would let
# mkifs write elsewhere, so every component is checked before anything is created.
SCRATCH="${COVE_SCRATCH_DIR:-$ROOT/.scratch}"
python3 - "$ROOT" "$SCRATCH" <<'PY' || exit 1
import os
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
scratch = Path(sys.argv[2])
scratch_root = root / ".scratch"


def fail(message: str) -> None:
    sys.exit(f"build_ifs.sh: refusing scratch dir: {message}")


if not scratch.is_absolute():
    fail(f"{scratch} is not absolute")
# Refuse '..' outright, before normpath collapses it: a symlinked component
# followed by '/..' lexically leaves the tree even though the link is not
# followed, so no resolved form of such a path is trustworthy.
if ".." in scratch.parts:
    fail(f"{scratch} contains a '..' segment")
# Lexical first: '..' is collapsed without following links, so every component
# below .scratch can be checked for being a symlink in its own right.
lexical = Path(os.path.normpath(scratch))
if lexical != scratch_root and not lexical.is_relative_to(scratch_root):
    fail(f"{scratch} is outside {scratch_root}")
if scratch_root.is_symlink():
    fail(f"{scratch_root} is a symlink")
current = scratch_root
for part in lexical.relative_to(scratch_root).parts:
    current /= part
    if current.is_symlink():
        fail(f"{current} is a symlink")
for child in (lexical / "tmp", lexical / "mkifs"):
    if child.is_symlink():
        fail(f"{child} is a symlink")
# And the real path must still land inside .scratch (defence in depth).
resolved = lexical.resolve()
if resolved != scratch_root and not resolved.is_relative_to(scratch_root):
    fail(f"{scratch} resolves outside {scratch_root} ({resolved})")
PY
mkdir -p "$SCRATCH"

# shellcheck disable=SC1091
source "$QNX_SDP/qnxsdp-env.sh"

cd "$ROOT"
mkdir -p build "$SCRATCH/tmp"

# Keep every compiler/mkifs intermediate inside gitignored scratch. TMPDIR is
# honoured by mkifs and the gcc/ld phases, but qcc's own driver scratch dir is
# named with glibc tmpnam(), which always returns /tmp. Bind .scratch/tmp over
# /tmp in a private mount namespace so nothing escapes scratch either way.
export TMPDIR="$SCRATCH/tmp"
# The env var is a hint, not proof: a caller may have exported it without ever
# entering a namespace. Compare device:inode so /tmp must really BE $TMPDIR.
tmp_id=$(stat -c '%d:%i' /tmp) || { echo 'build_ifs.sh: stat /tmp failed' >&2; exit 1; }
scratch_id=$(stat -c '%d:%i' "$TMPDIR") || { echo 'build_ifs.sh: stat TMPDIR failed' >&2; exit 1; }
[ -n "$tmp_id" ] && [ -n "$scratch_id" ] || { echo 'build_ifs.sh: empty stat output' >&2; exit 1; }
if [ "$tmp_id" != "$scratch_id" ]; then
    if ! command -v unshare >/dev/null 2>&1 ||
       ! unshare --user --map-root-user --mount true 2>/dev/null; then
        echo "build_ifs.sh: cannot create a private mount namespace to bind" \
             "$ROOT/.scratch/tmp over /tmp" >&2
        echo "build_ifs.sh: refusing to build on the host /tmp" >&2
        exit 1
    fi
    exec env COVE_TMP_ISOLATED=1 unshare --user --map-root-user --mount \
        bash -c 'mount --bind "$1" /tmp || { echo "build_ifs.sh: bind-mount of $1 over /tmp failed" >&2; exit 1; }; exec bash "$2"' _ \
        "$SCRATCH/tmp" "$ROOT/scripts/build_ifs.sh"
fi

# T-003 owns fixtures/hal_qnx.c. Until it lands, fall back to the spike fixture.
if [ -f fixtures/hal_qnx.c ]; then
    FIXTURE=../fixtures/hal_qnx.c
    FIXTURE_NAME=hal_qnx
else
    FIXTURE=spike_fixture.c
    FIXTURE_NAME=spike_fixture
fi

echo "build_ifs.sh: fixture source = $FIXTURE"
make -C qnx_agent FIXTURE="$FIXTURE" FIXTURE_NAME="$FIXTURE_NAME" all

# Install the fixture under the stable target name the build file expects.
# (The T-003 path already produces these names, so avoid a same-file copy.)
if [ "build/$FIXTURE_NAME.elf" != "build/hal_qnx.elf" ]; then
    cp -f "build/$FIXTURE_NAME.elf" build/hal_qnx.elf
fi

if [ ! -f "build/$FIXTURE_NAME.gcno" ]; then
    echo "build_ifs.sh: missing build/$FIXTURE_NAME.gcno" >&2
    exit 1
fi
if [ "build/$FIXTURE_NAME.gcno" != "build/hal_qnx.gcno" ]; then
    cp -f "build/$FIXTURE_NAME.gcno" build/hal_qnx.gcno
fi

COVE_BUILD="$ROOT/build"
export COVE_BUILD

# mkifs drops .sym artifacts next to the buildfile by default; keep them out of
# the repo root and inside gitignored scratch.
mkdir -p "$SCRATCH/mkifs"

mkifs -o "$SCRATCH/mkifs" qnx_agent/cove.build build/cove-x86_64.ifs

echo "build_ifs.sh: wrote build/cove-x86_64.ifs"
