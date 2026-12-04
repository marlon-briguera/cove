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
QNX_SDP="${QNX_SDP:-/home/pancho/qnx800}"

if [ ! -f "$QNX_SDP/qnxsdp-env.sh" ]; then
    echo "build_ifs.sh: QNX SDP not found at $QNX_SDP" >&2
    exit 1
fi

# shellcheck disable=SC1091
source "$QNX_SDP/qnxsdp-env.sh"

cd "$ROOT"
mkdir -p build .scratch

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
mkdir -p .scratch/mkifs

mkifs -o .scratch/mkifs qnx_agent/cove.build build/cove-x86_64.ifs

echo "build_ifs.sh: wrote build/cove-x86_64.ifs"
