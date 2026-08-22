UV := uv
NPM := npm
PYTHON := .venv/bin/python
SITE_PACKAGES := .venv/lib/python3.12/site-packages
EDITABLE_PTH := $(SITE_PACKAGES)/_editable_impl_warehouse_vpc.pth
EDGE_RUNTIME_ROOT ?= $(CURDIR)/data/phase1-edge-runtime
EDGE_RUNTIME_DETECTOR_CONFIG ?= $(CURDIR)/config/detector.json

.PHONY: bootstrap python-sync node-sync repair-python-visibility cloud-migrate \
	lint lint-python lint-node typecheck typecheck-python typecheck-node \
	test test-phase0 test-phase1 test-cloud test-edge test-contracts test-shared \
	test-web test-infra test-phase1-failure test-phase1-security phase1-env phase1-env-verify phase1-env-clean build synth \
	audit-python audit-node scan-secrets gitleaks-self-test scan-generated-artifacts \
	check-ci-security openapi-check openapi-write security-scan check \
	edge-runtime-install edge-runtime-capabilities edge-runtime-status \
	edge-runtime-start edge-runtime-stop edge-runtime-restart \
	edge-runtime-diagnostics edge-runtime-uninstall

# Command-line RUN_ID values are exported directly to the Python process. Never
# expand them into recipe text, where shell metacharacters would be re-parsed.
export RUN_ID

bootstrap: python-sync node-sync

python-sync:
	$(UV) sync --locked
	$(MAKE) repair-python-visibility

node-sync:
	$(NPM) ci

cloud-migrate:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/cloud_migrate.py

repair-python-visibility:
	@if [ "$$(uname -s)" = "Darwin" ]; then \
		chflags nohidden .venv .venv/lib .venv/lib/python3.12 $(SITE_PACKAGES) $(EDITABLE_PTH); \
	fi

edge-runtime-install:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" install

edge-runtime-capabilities:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" capabilities

edge-runtime-status:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" status

edge-runtime-start:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" start

edge-runtime-stop:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" stop

edge-runtime-restart:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" restart

edge-runtime-diagnostics:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" diagnostics

edge-runtime-uninstall:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(EDGE_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" uninstall --confirm

lint: lint-python lint-node

lint-python:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m ruff check src tests scripts

lint-node:
	$(NPM) run lint

typecheck: typecheck-python typecheck-node

typecheck-python:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m mypy --platform linux
	$(PYTHON) -m mypy --platform darwin

typecheck-node:
	$(NPM) run typecheck

test: test-phase0 test-phase1

test-phase0:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/test_*.py --junitxml=build/reports/pytest-phase0.xml

test-phase1: test-cloud test-edge test-contracts test-web test-infra

# P1-040 is the failure/compatibility gate.  It deliberately requires an
# already-created, run-scoped Docker environment so PostgreSQL/S3 emulator
# tests cannot silently skip their durable-boundary coverage.
test-phase1-failure:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase1/cloud --phase1-run-id "$${RUN_ID}" --junitxml=build/reports/pytest-phase1-failure-cloud.xml
	$(PYTHON) -m pytest tests/phase1/edge tests/phase1/contracts tests/phase1/shared --junitxml=build/reports/pytest-phase1-failure-local.xml
	$(NPM) run test --workspace @warehouse-vpc/web
	$(NPM) run test --workspace @warehouse-vpc/infra

# P1-041 is the serial security gate. It reuses P1-040's complete,
# run-scoped verification before running fresh supply-chain, repository,
# generated-artifact, and CI-workflow security scans. Keeping RUN_ID mandatory
# prevents security evidence from omitting durable cloud authorization tests.
# The generated-artifact scan includes JUnit output, so discard only stale
# generated XML reports before the gate creates the evidence it will scan.
test-phase1-security:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	@find build/reports -maxdepth 1 -type f -name '*.xml' -delete
	$(MAKE) --no-print-directory test-phase1-failure RUN_ID="$${RUN_ID}"
	$(MAKE) --no-print-directory security-scan

test-cloud:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase1/cloud --junitxml=build/reports/pytest-cloud.xml

test-edge:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase1/edge --junitxml=build/reports/pytest-edge.xml

test-contracts:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase1/contracts tests/phase1/shared \
		--junitxml=build/reports/pytest-contracts.xml

test-shared: test-contracts

test-web:
	$(NPM) run test --workspace @warehouse-vpc/web

test-infra:
	$(NPM) run test --workspace @warehouse-vpc/infra

phase1-env:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase1_environment.py up

phase1-env-verify:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase1_environment.py verify

phase1-env-clean:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase1_environment.py cleanup

build:
	$(NPM) run build

synth:
	$(NPM) run synth

audit-python:
	$(MAKE) --no-print-directory repair-python-visibility
	$(UV) run --locked pip-audit --local --skip-editable

audit-node:
	$(NPM) audit --audit-level=low

scan-secrets:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/scan_repository_secrets.py

gitleaks-self-test:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/scan_repository_secrets.py --self-test

scan-generated-artifacts: build synth
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/scan_repository_secrets.py --generated

check-ci-security:
	$(PYTHON) scripts/check_ci_security.py

openapi-check:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/generate_openapi.py --check

openapi-write:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/generate_openapi.py --write

security-scan: audit-python audit-node gitleaks-self-test scan-secrets scan-generated-artifacts check-ci-security

check: lint typecheck openapi-check test build synth security-scan
