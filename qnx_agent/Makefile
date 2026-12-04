# Cove target agent - QNX SDP 8.0 x86_64 (qcc -Vgcc_ntox86_64)
#
# Requires QNX_TARGET/QNX_HOST from /home/pancho/qnx800/qnxsdp-env.sh.
# All artifacts land in ../build. Nothing is written to guest disk.

CC      := qcc -Vgcc_ntox86_64
CFLAGS  := -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -O2 -g -fno-omit-frame-pointer -I.
LDFLAGS :=

# gcov is the collector chosen by the 90-minute spike (see ADR 0001).
COVERAGE_CFLAGS := -ftest-coverage -fprofile-arcs
# The fixture object is built at -O0 even though the agent is -O2: at -O2 the
# inliner folds hal_post/hal_trace into their callers, so their per-line
# counters collapse and fixtures/coverage.lock's pinned counts no longer match.
FIXTURE_OPT ?= -O0
LIBGCOV := $(QNX_HOST)/usr/lib/gcc/x86_64-pc-nto-qnx8.0.0/12.2.0/libgcov.a

BUILD := ../build

FIXTURE ?= $(firstword $(wildcard ../fixtures/hal_qnx.c) spike_fixture.c)
FIXTURE_NAME ?= $(if $(filter spike_fixture.c,$(FIXTURE)),spike_fixture,hal_qnx)

.PHONY: all clean

all: $(BUILD)/coverage_resmgr $(BUILD)/$(FIXTURE_NAME).elf

$(BUILD):
	mkdir -p $(BUILD)

# Transport layer is deliberately NOT instrumented: one .gcda per harvest,
# from the fixture only.
#
# -lsocket is intentionally NOT linked: the minimal cove.build image has no
# io-sock. coverage_resmgr dlopen()s libsocket.so.4 only for --transport tcp.
$(BUILD)/coverage_resmgr: coverage_resmgr.c coverage_proto.h | $(BUILD)
	$(CC) $(CFLAGS) -o $@ coverage_resmgr.c $(LDFLAGS)

$(BUILD)/collector_hooks.o: collector_hooks.c coverage_proto.h | $(BUILD)
	$(CC) $(CFLAGS) -c -o $@ collector_hooks.c

$(BUILD)/$(FIXTURE_NAME).elf: $(FIXTURE) $(BUILD)/collector_hooks.o coverage_proto.h | $(BUILD)
	$(CC) $(CFLAGS) $(FIXTURE_OPT) $(COVERAGE_CFLAGS) -c -o $(BUILD)/$(FIXTURE_NAME).o $(FIXTURE)
	$(CC) $(CFLAGS) -o $@ $(BUILD)/$(FIXTURE_NAME).o $(BUILD)/collector_hooks.o $(LIBGCOV) $(LDFLAGS)

clean:
	rm -f $(BUILD)/coverage_resmgr $(BUILD)/collector_hooks.o \
	      $(BUILD)/$(FIXTURE_NAME).o $(BUILD)/$(FIXTURE_NAME).elf \
	      $(BUILD)/$(FIXTURE_NAME).gcno
