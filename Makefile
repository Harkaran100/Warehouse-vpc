UV := uv
NPM := npm
PYTHON := .venv/bin/python
SITE_PACKAGES := .venv/lib/python3.12/site-packages
EDITABLE_PTH := $(SITE_PACKAGES)/_editable_impl_warehouse_vpc.pth
EDGE_RUNTIME_ROOT ?= $(CURDIR)/data/phase1-edge-runtime
EDGE_RUNTIME_DETECTOR_CONFIG ?= $(CURDIR)/config/detector.json
P2_LAB_RUNTIME_ROOT ?= $(CURDIR)/data/p2-028-edge-runtime
P2_LAB_ADMINISTRATION_ENDPOINT ?= https://app.warehouseproof.com
P2_LAB_CREDENTIAL_ENDPOINT ?= https://agent.warehouseproof.com
P2_LAB_CREDENTIAL_PROVIDER_ENDPOINT ?=
P2_LAB_CREDENTIAL_ROLE_ALIAS ?= warehouse-vpc-development-agent-credential
P2_LAB_MAX_SECONDS ?= 3600
P2_LAB_REVOKED_INSTALLATION_ID ?=

.PHONY: bootstrap python-sync node-sync repair-python-visibility cloud-migrate \
	lint lint-python lint-node typecheck typecheck-python typecheck-node \
	test test-phase0 test-phase0-regression test-phase1 test-cloud test-edge test-contracts test-shared \
	test-web test-infra test-phase1-failure test-phase1-security test-phase1-foundation-scenario test-phase1-e2e phase1-env phase1-env-verify phase1-env-clean build synth \
	test-phase2 test-phase2-contracts test-phase2-cloud test-phase2-edge test-phase2-shared test-phase2-web test-phase2-infra test-phase2-failure test-phase2-security test-phase2-vertical-slice-scenario test-phase2-e2e test-phase0-synthetic-regression phase2-env phase2-env-verify phase2-env-clean \
	audit-python audit-node scan-secrets gitleaks-self-test scan-generated-artifacts \
	check-ci-security openapi-check openapi-write security-scan check \
	edge-runtime-install edge-runtime-capabilities edge-runtime-status \
	edge-runtime-start edge-runtime-stop edge-runtime-restart \
	edge-runtime-diagnostics edge-runtime-uninstall \
	p2-lab-install p2-lab-pair p2-lab-run p2-lab-clean-revoked \
	phase2-aws-package phase2-aws-policy phase2-aws-preflight phase2-aws-bootstrap \
	phase2-aws-deploy phase2-aws-verify phase2-aws-teardown

# Command-line RUN_ID values are exported directly to the Python process. Never
# expand them into recipe text, where shell metacharacters would be re-parsed.
export RUN_ID
export P2_LAB_REVOKED_INSTALLATION_ID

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

p2-lab-install:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.runtime --root "$(P2_LAB_RUNTIME_ROOT)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" install

p2-lab-pair:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m warehouse_vpc.edge.lab_runtime --root "$(P2_LAB_RUNTIME_ROOT)" pair --administration-endpoint "$(P2_LAB_ADMINISTRATION_ENDPOINT)"

p2-lab-run:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$(P2_LAB_CREDENTIAL_PROVIDER_ENDPOINT)" || (echo "P2_LAB_CREDENTIAL_PROVIDER_ENDPOINT is required" >&2; exit 2)
	$(PYTHON) -m warehouse_vpc.edge.lab_runtime --root "$(P2_LAB_RUNTIME_ROOT)" run --credential-endpoint "$(P2_LAB_CREDENTIAL_ENDPOINT)" --credential-provider-endpoint "$(P2_LAB_CREDENTIAL_PROVIDER_ENDPOINT)" --credential-role-alias "$(P2_LAB_CREDENTIAL_ROLE_ALIAS)" --detector-config "$(EDGE_RUNTIME_DETECTOR_CONFIG)" --maximum-seconds "$(P2_LAB_MAX_SECONDS)"

p2-lab-clean-revoked:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${P2_LAB_REVOKED_INSTALLATION_ID}" || (echo "P2_LAB_REVOKED_INSTALLATION_ID is required" >&2; exit 2)
	$(PYTHON) -m warehouse_vpc.edge.lab_runtime --root "$(P2_LAB_RUNTIME_ROOT)" cleanup-revoked --installation-id "$${P2_LAB_REVOKED_INSTALLATION_ID}" --confirm-cloud-revocation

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

# P1-042 re-executes every Phase 0 boundary on the supported macOS/MPS host.
# The script creates one private, ignored run directory under build and never
# writes evidence, review state, or runtime state into tracked data paths.
test-phase0-regression:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/test_*.py -m 'not integration' --junitxml=build/reports/pytest-phase0-unit.xml
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) -m pytest tests/test_agent.py -m integration --junitxml=build/reports/pytest-phase0-mps.xml
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase1_e2e_host.py --artifact-root build/phase1-e2e

test-phase1: test-cloud test-edge test-contracts test-web test-infra

# P1-040 is the failure/compatibility gate.  It deliberately requires an
# already-created, run-scoped Docker environment so PostgreSQL/S3 emulator
# tests cannot silently skip their durable-boundary coverage.
test-phase1-failure:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase1/cloud --phase1-run-id "$${RUN_ID}" --junitxml=build/reports/pytest-phase1-failure-cloud.xml
	$(MAKE) --no-print-directory repair-python-visibility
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

# P1-042 maps the approved 15-step foundation scenario to the owning,
# integration-grade tests in order. These tests use run-scoped PostgreSQL and
# AWS-emulator state where required; the development-host and Phase 0 paths run
# below in test-phase1-e2e.
test-phase1-foundation-scenario:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(PYTHON) -m pytest \
		tests/phase1/cloud/test_tenant_bootstrap.py::test_bootstrap_converges_to_one_audited_tenant_and_ordinary_facility_flow \
		tests/phase1/cloud/test_pairing.py::test_confirmed_pairing_is_single_use_idempotent_and_audited \
		tests/phase1/cloud/test_setup.py::test_setup_service_reuses_scoped_domain_records_and_never_retains_challenge_plaintext \
		tests/phase1/cloud/test_credentials.py::test_create_replace_is_authorized_masked_and_never_persists_plaintext \
		tests/phase1/cloud/test_configuration_polling.py::test_credential_delivery_pins_one_version_to_a_retried_paired_operation \
		tests/phase1/cloud/test_configuration_polling.py::test_configuration_acknowledgement_is_idempotent_and_projects_only_exact_applied_state \
		tests/phase1/cloud/test_configuration_publication.py::test_unresolved_or_incompatible_bundle_cannot_publish \
		tests/phase1/edge/test_phase0_outbox.py::test_adaptation_creates_complete_event_evidence_and_outbox_set \
		tests/phase1/cloud/test_event_ingest.py::test_evidence_delivery_authorizes_one_manifest_then_verifies_one_exact_object \
		tests/phase1/edge/test_outbox_sync.py::test_lost_put_response_reconciles_before_any_second_upload \
		tests/phase1/cloud/test_health.py::test_server_time_projects_stale_offline_and_revoked_once \
		tests/phase1/edge/test_trust_lifecycle.py::test_rotation_stages_keychain_material_then_records_only_a_digest \
		tests/phase1/cloud/test_pairing.py::test_revocation_fails_closed_before_provider_reconciliation \
		tests/phase1/cloud/test_agent_auth.py::test_forged_revoked_and_cross_facility_requests_are_safe_and_audited \
		tests/phase1/shared/test_observability_canary.py::test_runtime_canary_traverses_every_implemented_output_channel \
		--phase1-run-id "$${RUN_ID}" --junitxml=build/reports/pytest-phase1-foundation-scenario.xml

# The final engineering gate combines the documented 15-step platform evidence
# with all Phase 0 unit, real-MPS, public-script, damaged-source, shutdown, and
# recorded-video regressions. P1-041 remains a completed prerequisite and is
# deliberately not re-run here, avoiding duplicated dependency/secret scans.
test-phase1-e2e:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase1-env is required" >&2; exit 2)
	$(MAKE) --no-print-directory test-phase1-foundation-scenario RUN_ID="$${RUN_ID}"
	$(MAKE) --no-print-directory test-phase0-regression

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

# P2-003 keeps future live-workflow tests separate from Phase 1. These targets
# use only fake frames/sources and the local PostgreSQL/Moto environment; they
# neither authenticate to AWS nor open an RTSP connection.
test-phase2: test-phase2-contracts test-phase2-cloud test-phase2-edge test-phase2-shared test-phase2-web test-phase2-infra

test-phase2-contracts:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase2/contracts --junitxml=build/reports/pytest-phase2-contracts.xml

test-phase2-cloud:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase2-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase2/cloud --phase2-run-id "$${RUN_ID}" --junitxml=build/reports/pytest-phase2-cloud.xml

test-phase2-edge:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase2/edge --junitxml=build/reports/pytest-phase2-edge.xml

test-phase2-shared:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/phase2/shared --junitxml=build/reports/pytest-phase2-shared.xml

test-phase2-web:
	$(NPM) run test:phase2 --workspace @warehouse-vpc/web

test-phase2-infra:
	$(NPM) run test:phase2 --workspace @warehouse-vpc/infra

# P2-023 is the serial failure/compatibility gate. It composes the existing
# run-scoped P2 suite with the already-complete P1 durable gate and Phase 0
# regression runner; it creates no cloud account, camera, or alternate harness.
# Both run identities are mandatory so either durable-cloud boundary fails loudly
# instead of silently skipping tests that require its isolated environment.
test-phase2-failure:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase2-env is required" >&2; exit 2)
	@test -n "$${PHASE1_RUN_ID}" || (echo "PHASE1_RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(MAKE) --no-print-directory phase2-env-verify RUN_ID="$${RUN_ID}"
	$(MAKE) --no-print-directory phase1-env-verify RUN_ID="$${PHASE1_RUN_ID}"
	$(MAKE) --no-print-directory test-phase2 RUN_ID="$${RUN_ID}"
	$(MAKE) --no-print-directory test-phase1-failure RUN_ID="$${PHASE1_RUN_ID}"
	$(MAKE) --no-print-directory test-phase0-regression

# P2-024 re-runs the durable P2-023 boundary before fresh dependency, secret,
# generated-artifact, CI, and adversarial output-inventory verification. Clear
# only stale JUnit reports so every scanned report belongs to this gate.
test-phase2-security:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase2-env is required" >&2; exit 2)
	@test -n "$${PHASE1_RUN_ID}" || (echo "PHASE1_RUN_ID from make phase1-env is required" >&2; exit 2)
	@mkdir -p build/reports
	@find build/reports -maxdepth 1 -type f -name '*.xml' -delete
	$(MAKE) --no-print-directory test-phase2-failure RUN_ID="$${RUN_ID}" PHASE1_RUN_ID="$${PHASE1_RUN_ID}"
	$(MAKE) --no-print-directory security-scan
	$(PYTHON) scripts/phase2_security_verification.py --phase2-run-id "$${RUN_ID}"

# P2-025 runs one genuinely composed cloud-authority -> edge-evidence -> cloud-
# review journey. The remaining selectors are explicit source/recovery safety
# supplements, not substitutes for cross-boundary composition.
test-phase2-vertical-slice-scenario:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase2-env is required" >&2; exit 2)
	@mkdir -p build/reports
	$(PYTHON) -m pytest \
		tests/phase2/cloud/test_composed_vertical_slice.py::test_composed_configuration_evidence_delivery_and_review_journey \
		tests/phase2/edge/test_live_source.py::test_source_test_admits_h264_with_advertised_audio_but_subscribes_to_video_only \
		tests/phase2/edge/test_live_execution.py::test_reconnect_ends_old_session_opens_gap_and_resets_pipeline \
		tests/phase2/edge/test_live_execution.py::test_configuration_change_during_detection_cannot_emit_a_gap_spanning_candidate \
		tests/phase2/edge/test_live_control.py::test_credential_or_storage_failure_blocks_without_monitoring \
		tests/phase2/edge/test_live_control.py::test_explicit_pause_bypasses_start_only_credential_host_and_storage_gates \
		--phase2-run-id "$${RUN_ID}" --junitxml=build/reports/pytest-phase2-vertical-slice.xml
	$(NPM) run test:phase2 --workspace @warehouse-vpc/web
	$(NPM) run test:phase2 --workspace @warehouse-vpc/infra

# P2-025 deliberately excludes the Phase 0 real-MPS integration marker. The
# P2 local scenario is synthetic and must remain executable without MPS; P2-029
# owns supported-host and camera measurement. Phase 0 unit/fault assertions are
# still re-run unchanged.
test-phase0-synthetic-regression:
	$(MAKE) --no-print-directory repair-python-visibility
	@mkdir -p build/reports
	$(PYTHON) -m pytest tests/test_*.py -m 'not integration' --junitxml=build/reports/pytest-phase0-synthetic.xml

# P2-025 composes the ordered synthetic user journey with the durable Phase 1
# regression boundary and fresh generated-artifact scan. P2-024 security is an
# already-complete prerequisite; this target makes no AWS, RTSP, or MPS claim.
test-phase2-e2e:
	$(MAKE) --no-print-directory repair-python-visibility
	@test -n "$${RUN_ID}" || (echo "RUN_ID from make phase2-env is required" >&2; exit 2)
	@test -n "$${PHASE1_RUN_ID}" || (echo "PHASE1_RUN_ID from make phase1-env is required" >&2; exit 2)
	$(MAKE) --no-print-directory test-phase2-vertical-slice-scenario RUN_ID="$${RUN_ID}"
	$(MAKE) --no-print-directory test-phase1-failure RUN_ID="$${PHASE1_RUN_ID}"
	$(MAKE) --no-print-directory test-phase0-synthetic-regression
	$(MAKE) --no-print-directory scan-generated-artifacts

phase2-env:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase2_environment.py up

phase2-env-verify:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase2_environment.py verify

phase2-env-clean:
	$(MAKE) --no-print-directory repair-python-visibility
	PATH="$(HOME)/.docker/bin:$(PATH)" $(PYTHON) scripts/phase2_environment.py cleanup

# P2-026 local assembly and P2-027 explicitly authorized account operations.
# Package/policy are credential-free. Every mutating target fails closed unless
# the caller supplies its exact action-specific CONFIRM phrase.
phase2-aws-package:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_package.py

phase2-aws-policy:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py policy

phase2-aws-preflight:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py preflight

phase2-aws-bootstrap:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py bootstrap --confirm "$(CONFIRM)"

phase2-aws-deploy:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py deploy --confirm "$(CONFIRM)"

phase2-aws-verify:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py verify

phase2-aws-teardown:
	$(MAKE) --no-print-directory repair-python-visibility
	$(PYTHON) scripts/phase2_aws_environment.py teardown --confirm "$(CONFIRM)"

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
