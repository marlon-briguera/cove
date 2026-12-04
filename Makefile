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
	@mkdir -p out
	@PYTHONPATH=src $(PYTHON) -m cove plan --demo --lock fixtures/coverage.lock --html $(REPORT_OUT)

build-ifs:
	@./scripts/build_ifs.sh

clean:
	@rm -rf build out .pytest_cache
