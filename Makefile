FWD_EXECUTABLE ?= fwd
ifneq ("$(wildcard .venv/bin/python)","")
PYTHON ?= .venv/bin/python
else ifneq ("$(shell command -v python3.11 2>/dev/null)","")
PYTHON ?= python3.11
else
PYTHON ?= python3
endif

PROTO_PYTHON_VENV ?= tools/proto-python
PROTO_PYTHON := $(PROTO_PYTHON_VENV)/bin/python
PROTO_PYTHON_READY := $(PROTO_PYTHON_VENV)/.ready
PROTO_GRPCIO_VERSION ?= 1.78.0
PROTO_GRPCIO_TOOLS_VERSION ?= 1.78.0
PROTO_PROTOBUF_VERSION ?= 6.33.6
TEST_PATTERN ?= test_*.py
INTEGRATION_TESTS ?=
TEST_RUNNER ?= -m unittest
COVERAGE_TEST_RUNNER := -m coverage run --append -m unittest
.PHONY: test test-integration coverage ci release publish deploy up down test-docker-image test-hosted-grpc-route proto proto-check proto-python-tools

test:
	$(PYTHON) $(TEST_RUNNER) discover -s tests -p '$(TEST_PATTERN)'

test-integration:
	PYTHONPATH=tests/integration:tests $(PYTHON) $(TEST_RUNNER) $(or $(INTEGRATION_TESTS),discover -s tests/integration)

coverage:
	$(PYTHON) -m coverage erase
	$(MAKE) test TEST_PATTERN='test_*.py' TEST_RUNNER='$(COVERAGE_TEST_RUNNER)'
	$(MAKE) test-integration INTEGRATION_TESTS= TEST_RUNNER='$(COVERAGE_TEST_RUNNER)'
	$(PYTHON) -m coverage report -m

ci: proto-check coverage

test-docker-image:
	./scripts/test-docker-image.sh

test-hosted-grpc-route:
	$(PYTHON) scripts/verify_hosted_grpc_route.py

up:
	./scripts/up.sh

down:
	./scripts/down.sh

proto: proto-python-tools
	$(PROTO_PYTHON) scripts/generate_grpc_stubs.py

proto-check: proto-python-tools
	$(PROTO_PYTHON) scripts/generate_grpc_stubs.py --check

proto-python-tools: $(PROTO_PYTHON_READY)

$(PROTO_PYTHON_READY): Makefile
	@set -e; \
	if ! bootstrap_python="$$(command -v python3.11 || command -v python3)"; then \
		echo "Error: python3.11 or python3 is required to bootstrap protobuf tools." >&2; \
		exit 1; \
	fi; \
	rm -rf "$(PROTO_PYTHON_VENV)"; \
	"$$bootstrap_python" -m venv "$(PROTO_PYTHON_VENV)"; \
	"$(PROTO_PYTHON)" -m pip install --upgrade pip >/dev/null; \
	"$(PROTO_PYTHON)" -m pip install "grpcio==$(PROTO_GRPCIO_VERSION)" "grpcio-tools==$(PROTO_GRPCIO_TOOLS_VERSION)" "protobuf==$(PROTO_PROTOBUF_VERSION)" >/dev/null; \
	touch "$(PROTO_PYTHON_READY)"

release publish deploy:
	@application_root="$$(git rev-parse --show-toplevel)"; \
	"$(FWD_EXECUTABLE)" "$@" --app-root "$${application_root}"
