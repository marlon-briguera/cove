.PHONY: help check-fast check-full ensure-scratch demo-smoke build-ifs clean

PYTHON ?= python3
PYTEST ?= pytest
IFS_OUT ?= build/cove-x86_64.ifs
REPORT_OUT ?= out/report.html
SCRATCH := $(CURDIR)/.scratch
SCRATCH_TMP := $(SCRATCH)/tmp
# The recipe checks $QNX_SDP itself: Make's strip/wildcard would silently accept
# '/home/pancho/qnx800 ' by dropping the space. An explicitly empty QNX_SDP stays
# empty, so it is refused rather than read as /.
# A command-line override is refused because GNU Make 4.4.1 strips leading
# whitespace from 'QNX_SDP= /path' before it reaches the export, hiding the bad
# value.
ifeq ($(origin QNX_SDP), command line)
$(error QNX_SDP must be passed via the environment, not the command line (GNU Make strips leading whitespace): QNX_SDP=/path/to/qnx800 make check-full)
endif
QNX_SDP ?= /home/pancho/qnx800
export QNX_SDP

help:
	@echo "Targets:"
	@echo "  make check-fast   - Syntax check + unit tests (<10s, no QEMU required)"
	@echo "  make check-full   - check-fast + live integration tests (needs QNX SDP + QEMU)"
	@echo "  make demo-smoke   - Run disclosed ?demo=1 fixture check"
	@echo "  make build-ifs    - Build QNX 8.0 x86_64 IFS image via scripts/build_ifs.sh"
	@echo "  make clean        - Remove build/ and out/ artifacts"

# Every pytest run stages under .scratch/, so nothing probes /tmp or an external
# dir. A symlinked .scratch (or .scratch/tmp) is refused, never followed.
ensure-scratch:
	@if [ -L "$(SCRATCH)" ]; then \
		echo "cove: refusing to run: $(SCRATCH) is a symlink outside the checkout" >&2; \
		exit 1; \
	fi
	@mkdir -p "$(SCRATCH_TMP)"
	@if [ -L "$(SCRATCH_TMP)" ] || [ ! -d "$(SCRATCH_TMP)" ]; then \
		echo "cove: refusing to run: $(SCRATCH_TMP) is not a real directory" >&2; \
		exit 1; \
	fi

check-fast: ensure-scratch
	@$(PYTHON) -m compileall -q src tests
	@if ls tests/unit/test_*.py >/dev/null 2>&1; then \
		TMPDIR="$(SCRATCH_TMP)" TEMP="$(SCRATCH_TMP)" TMP="$(SCRATCH_TMP)" \
		PYTHONPATH=src $(PYTEST) tests/unit; \
	else \
		echo "check-fast: no unit tests yet (scaffold only)"; \
	fi

# Fail closed on a missing prerequisite: pytest would skip the live suite and the
# gate would report success with 0 integration tests ever run.
# '-z' first: bash would otherwise test '' as '/' + '/qnxsdp-env.sh'.
check-full: check-fast
	@missing=""; \
	if [ -z "$$QNX_SDP" ] || [ ! -f "$$QNX_SDP/qnxsdp-env.sh" ]; then \
		missing="$$missing QNX SDP (QNX_SDP='$$QNX_SDP' has no regular qnxsdp-env.sh)"; \
	fi; \
	command -v qemu-system-x86_64 >/dev/null 2>&1 || \
		missing="$$missing qemu-system-x86_64"; \
	if [ -n "$$missing" ]; then \
		echo "check-full: missing prerequisite(s):$$missing" >&2; \
		echo "check-full: the live QNX 8.0 suite would skip, so this gate would" \
			"pass with 0 live tests" >&2; \
		echo "check-full: install the above, or run 'make check-fast' for the" \
			"host-only gate" >&2; \
		exit 1; \
	fi
	@if ls tests/integration/test_*.py >/dev/null 2>&1; then \
		TMPDIR="$(SCRATCH_TMP)" TEMP="$(SCRATCH_TMP)" TMP="$(SCRATCH_TMP)" \
		PYTHONPATH=src $(PYTEST) tests/integration; \
	else \
		echo "check-full: no integration tests yet (scaffold only)"; \
	fi

demo-smoke:
	@mkdir -p out .scratch
	@out=$$(PYTHONPATH=src $(PYTHON) -m cove plan --demo --lock fixtures/coverage.lock --html $(REPORT_OUT)); \
	status=$$?; \
	printf '%s\n' "$$out"; \
	if [ $$status -ne 1 ]; then echo "demo-smoke: FAIL seeded drift must exit 1, got $$status" >&2; exit 1; fi; \
	for class in newly-uncovered covered-but-expected-zero stale never-hit-qnx-only; do \
		printf '%s\n' "$$out" | grep -q "1 $$class" || \
			{ echo "demo-smoke: FAIL missing positive count for $$class" >&2; exit 1; }; \
	done; \
	drifts=$$(printf '%s\n' "$$out" | grep -E '^  [-+~!] '); \
	[ -n "$$drifts" ] || { echo "demo-smoke: FAIL no drift diff lines" >&2; exit 1; }; \
	for expected in "- fixtures/hal_qnx.c:39 " "+ fixtures/hal_qnx.c:55 " \
		"~ fixtures/hal_qnx.c:999 " "! fixtures/hal_qnx.c:57 "; do \
		printf '%s\n' "$$drifts" | grep -qF -- "$$expected" || \
			{ echo "demo-smoke: FAIL missing diff line $$expected" >&2; exit 1; }; \
	done; \
	unstable=$$(PYTHONPATH=src $(PYTHON) -m cove plan --demo --demo-unstable \
		--lock fixtures/coverage.lock --html .scratch/demo-unstable.html); \
	ustatus=$$?; \
	printf '%s\n' "$$unstable"; \
	if [ $$ustatus -ne 1 ]; then echo "demo-smoke: FAIL unstable must exit 1, got $$ustatus" >&2; exit 1; fi; \
	printf '%s\n' "$$unstable" | grep -q UNSTABLE || \
		{ echo "demo-smoke: FAIL unstable run did not print UNSTABLE" >&2; exit 1; }; \
	echo "demo-smoke: OK — 4 drift classes + UNSTABLE, exit 1"

build-ifs:
	@./scripts/build_ifs.sh

clean:
	@rm -rf build out .pytest_cache
