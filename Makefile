.PHONY: help check-fast check-full demo-smoke build-ifs clean

PYTHON ?= python3
PYTEST ?= pytest
IFS_OUT ?= build/cove-x86_64.ifs
REPORT_OUT ?= out/report.html

help:
	@echo "Targets:"
	@echo "  make check-fast   - Syntax check + unit tests (<10s, no QEMU required)"
	@echo "  make check-full   - check-fast + integration tests (QNX IFS + live QEMU when built)"
	@echo "  make demo-smoke   - Run disclosed ?demo=1 fixture check"
	@echo "  make build-ifs    - Build QNX 8.0 x86_64 IFS image via scripts/build_ifs.sh"
	@echo "  make clean        - Remove build/ and out/ artifacts"

check-fast:
	@$(PYTHON) -m compileall -q src tests
	@if ls tests/unit/test_*.py >/dev/null 2>&1; then \
		PYTHONPATH=src $(PYTEST) -q tests/unit; \
	else \
		echo "check-fast: no unit tests yet (scaffold only)"; \
	fi

check-full: check-fast
	@if ls tests/integration/test_*.py >/dev/null 2>&1; then \
		PYTHONPATH=src $(PYTEST) -q tests/integration; \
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
