UV := uv
NPM := npm
PYTHON := .venv/bin/python
SITE_PACKAGES := .venv/lib/python3.12/site-packages
EDITABLE_PTH := $(SITE_PACKAGES)/_editable_impl_warehouse_vpc.pth

.PHONY: bootstrap python-sync node-sync repair-python-visibility \
	lint lint-python lint-node typecheck typecheck-python typecheck-node \
	test test-phase0 test-phase1 test-cloud test-edge test-contracts test-shared \
	test-web test-infra build synth check

bootstrap: python-sync node-sync

python-sync:
	$(UV) sync --locked
	$(MAKE) repair-python-visibility

node-sync:
	$(NPM) ci

repair-python-visibility:
	@if [ "$$(uname -s)" = "Darwin" ]; then \
		chflags nohidden .venv .venv/lib .venv/lib/python3.12 $(SITE_PACKAGES) $(EDITABLE_PTH); \
	fi

lint: lint-python lint-node

lint-python:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m ruff check src tests scripts

lint-node:
	$(NPM) run lint

typecheck: typecheck-python typecheck-node

typecheck-python:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m mypy

typecheck-node:
	$(NPM) run typecheck

test: test-phase0 test-phase1

test-phase0:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m pytest tests/test_*.py

test-phase1: test-cloud test-edge test-contracts test-web test-infra

test-cloud:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m pytest tests/phase1/cloud

test-edge:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m pytest tests/phase1/edge

test-contracts:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m pytest tests/phase1/contracts tests/phase1/shared

test-shared: test-contracts

test-web:
	$(NPM) run test --workspace @warehouse-vpc/web

test-infra:
	$(NPM) run test --workspace @warehouse-vpc/infra

build:
	$(NPM) run build

synth:
	$(NPM) run synth

check: lint typecheck test build synth
