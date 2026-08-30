"""P2-004 compatibility fixtures for both future cloud and edge consumers."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AgentCapabilityAdvertisement,
    CompatibleRepresentation,
    negotiate_contract,
)
from warehouse_vpc.contracts.configuration import ConfigurationBundle
from warehouse_vpc.contracts.live import (
    LIVE_CONTRACT_CATALOGUE,
    CameraObservedState,
    CameraOperationalObservation,
    CoverageGap,
    CoverageGapReason,
    DesiredLiveState,
    LiveEventEvidenceProvenance,
    LiveShadowCompatibility,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    ProcedureConfirmationReference,
    SetupOperationTerminalState,
    SourceTestRequest,
    SourceTestResult,
    validate_setup_result_for_request,
)

_FIXTURES = Path(__file__).parent / "fixtures"
_P1_FIXTURES = Path(__file__).parents[2] / "phase1" / "contracts" / "fixtures"


def _fixture() -> dict[str, Any]:
    return cast(
        dict[str, Any],
        json.loads((_FIXTURES / "live_contract_core.json").read_text(encoding="utf-8")),
    )


def _happy_bundle_input() -> dict[str, Any]:
    fixture = _fixture()["happy"]
    semantic = LiveShadowSemanticConfiguration.model_validate(fixture["semantic_configuration"])
    semantic_digest = semantic.semantic_digest
    assert semantic_digest == fixture["bundle"]["semantic_digest"]
    confirmation = deepcopy(fixture["confirmation"])
    confirmation["semantic_digest"] = semantic_digest
    confirmation_model = ProcedureConfirmationReference.model_validate(confirmation)
    result = deepcopy(fixture["bundle"])
    result["semantic_configuration"] = semantic.model_dump(mode="json")
    result["semantic_digest"] = semantic_digest
    result["confirmation"] = confirmation_model.model_dump(mode="json")
    compatibility = LiveShadowCompatibility.model_validate(result["compatibility"])
    result["compatibility"] = compatibility.model_dump(mode="json")
    digest_input = {
        "semantic_configuration": result["semantic_configuration"],
        "semantic_digest": result["semantic_digest"],
        "confirmation": result["confirmation"],
        "desired_state": result["desired_state"],
        "location_profile_content": result["location_profile_content"],
        "threshold_policy_content": result["threshold_policy_content"],
        "compatibility": result["compatibility"],
    }
    result["content_digest"] = canonical_sha256(digest_input)
    assert result["content_digest"] == fixture["bundle"]["content_digest"]
    return cast(dict[str, Any], result)


def _for_cloud(value: dict[str, Any]) -> LiveShadowConfigurationBundle:
    """Future cloud persistence uses this same strict, no-I/O parser."""

    return LiveShadowConfigurationBundle.model_validate(value)


def _for_edge(value: dict[str, Any]) -> LiveShadowConfigurationBundle:
    """Future edge application uses the identical shared representation."""

    return LiveShadowConfigurationBundle.model_validate(value)


def test_happy_golden_bundle_converges_for_cloud_and_edge() -> None:
    bundle_input = _happy_bundle_input()
    cloud_bundle = _for_cloud(bundle_input)
    edge_bundle = _for_edge(json.loads(canonical_bytes(bundle_input)))

    assert cloud_bundle == edge_bundle
    assert cloud_bundle.semantic_digest == cloud_bundle.semantic_configuration.semantic_digest
    assert cloud_bundle.desired_state is DesiredLiveState.SHADOW
    assert cloud_bundle.semantic_configuration.procedure.template_id == "W-SAF-004"
    assert cloud_bundle.semantic_configuration.evidence_policy.media_retention_days == 30
    assert cloud_bundle.semantic_configuration.evidence_policy.metadata_retention_months == 12


def test_semantic_change_invalidates_prior_confirmation() -> None:
    changed = _happy_bundle_input()
    changed["semantic_configuration"]["threshold_policy"]["version"] = 2

    with pytest.raises(ValidationError, match="semantic_digest does not match"):
        LiveShadowConfigurationBundle.model_validate(changed)


@pytest.mark.parametrize("consumer", (_for_cloud, _for_edge))
def test_cloud_and_edge_consumers_reject_invalid_and_secret_bearing_shapes(
    consumer: object,
) -> None:
    invalid = _happy_bundle_input()
    invalid["semantic_configuration"]["location_profile"]["camera_id"] = (
        "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    )
    canary = _fixture()["redaction_canary"]
    invalid["semantic_configuration"]["source_canary"] = canary

    with pytest.raises(ValidationError) as failure:
        cast(Any, consumer)(invalid)

    assert canary not in str(failure.value)


def test_invalid_cross_scope_and_oversized_inputs_fail_closed() -> None:
    request = _fixture()["operations"]["source_test_request"]
    valid = SourceTestRequest.model_validate(request)
    assert valid.scope.camera_id == "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    cross_scope = deepcopy(_fixture()["operations"]["source_test_success"])
    cross_scope["scope"]["camera_id"] = "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    with pytest.raises(ValueError, match="camera scope"):
        validate_setup_result_for_request(valid, SourceTestResult.model_validate(cross_scope))

    oversized = deepcopy(_fixture()["operations"]["camera_busy"])
    oversized["diagnostics"] = [{"code": "CAMERA_BUSY"}] * 9
    with pytest.raises(ValidationError):
        SourceTestResult.model_validate(oversized)


def test_setup_result_has_explicit_busy_terminal_state_and_safe_facts_only() -> None:
    busy = SourceTestResult.model_validate(_fixture()["operations"]["camera_busy"])

    assert busy.terminal_state is SetupOperationTerminalState.CAMERA_BUSY
    assert busy.facts is None
    assert busy.diagnostics[0].code == "CAMERA_BUSY"


def test_redaction_and_unknown_source_fields_do_not_become_safe_contract_content() -> None:
    candidate = _happy_bundle_input()
    canary = _fixture()["redaction_canary"]
    candidate["semantic_configuration"]["source_canary"] = canary

    with pytest.raises(ValidationError) as failure:
        LiveShadowConfigurationBundle.model_validate(candidate)

    assert canary not in str(failure.value)
    assert canary not in json.dumps(_for_cloud(_happy_bundle_input()).model_dump(mode="json"))


def test_operational_states_and_coverage_gaps_distinguish_requested_from_observed() -> None:
    bundle = _for_cloud(_happy_bundle_input())
    scope = bundle.semantic_configuration.scope
    observation = CameraOperationalObservation(
        scope=scope,
        configuration_bundle_id=bundle.configuration_bundle_id,
        configuration_content_digest=bundle.content_digest,
        requested_state=DesiredLiveState.SHADOW,
        acknowledged_state=DesiredLiveState.SHADOW,
        observed_state=CameraObservedState.MONITORING,
        observed_at=datetime(2026, 8, 23, 12, 4, tzinfo=UTC),
        stream_session_id="stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    gap = CoverageGap(
        scope=scope,
        prior_stream_session_id=observation.stream_session_id,
        started_at=datetime(2026, 8, 23, 12, 5, tzinfo=UTC),
        reason=CoverageGapReason.SOURCE_DECODE_FAILED,
    )

    assert observation.requested_state is DesiredLiveState.SHADOW
    assert gap.ended_at is None
    assert gap.reason is CoverageGapReason.SOURCE_DECODE_FAILED
    assert CameraObservedState.INFERENCE_UNAVAILABLE.value == "INFERENCE_UNAVAILABLE"
    assert CameraObservedState.EVIDENCE_UNAVAILABLE.value == "EVIDENCE_UNAVAILABLE"
    assert CoverageGapReason.INFERENCE_UNAVAILABLE.value == "INFERENCE_UNAVAILABLE"
    assert CoverageGapReason.EVIDENCE_UNAVAILABLE.value == "EVIDENCE_UNAVAILABLE"
    assert CameraObservedState.RUNTIME_UNAVAILABLE.value == "RUNTIME_UNAVAILABLE"
    assert CoverageGapReason.RUNTIME_UNAVAILABLE.value == "RUNTIME_UNAVAILABLE"
    with pytest.raises(ValidationError, match="monitoring requires"):
        CameraOperationalObservation(
            scope=scope,
            requested_state=DesiredLiveState.PAUSED,
            observed_state=CameraObservedState.MONITORING,
            observed_at=datetime(2026, 8, 23, 12, 5, tzinfo=UTC),
            stream_session_id="stream_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )


def test_live_provenance_reuses_existing_event_evidence_session_configuration_and_outbox_ids() -> None:
    bundle = _for_cloud(_happy_bundle_input())
    semantic = bundle.semantic_configuration
    provenance = LiveEventEvidenceProvenance(
        scope=semantic.scope,
        processing_run_id="run_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        stream_session_id="stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_bundle_id=bundle.configuration_bundle_id,
        configuration_content_digest=bundle.content_digest,
        semantic_digest=bundle.semantic_digest,
        confirmation_operation_id=bundle.confirmation.confirmation_operation_id,
        location_profile=semantic.location_profile,
        procedure=semantic.procedure,
        model_pipeline=semantic.model_pipeline,
        event_id="evt_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        outbox_item_id="outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )

    assert provenance.stream_session_id.startswith("stream_")
    assert provenance.outbox_item_id.startswith("outbox_")


def test_live_capability_negotiation_has_old_current_and_next_version_outcomes() -> None:
    definition = LIVE_CONTRACT_CATALOGUE.definition("live-shadow.configuration")
    assert definition is not None
    advertisements = _fixture()["capability_advertisements"]
    with pytest.raises(ValidationError):
        AgentCapabilityAdvertisement.model_validate(advertisements["old"])
    current = AgentCapabilityAdvertisement.model_validate(advertisements["current"])
    next_version = AgentCapabilityAdvertisement.model_validate(advertisements["next"])

    assert isinstance(
        negotiate_contract(
            definition,
            current,
            correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        ),
        CompatibleRepresentation,
    )
    selected = negotiate_contract(
        definition,
        next_version,
        correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    )
    assert isinstance(selected, CompatibleRepresentation)
    assert selected.selected_schema_version == 1


def test_legacy_non_live_fixture_keeps_its_canonical_phase1_meaning() -> None:
    fixture = cast(
        dict[str, Any],
        json.loads((_P1_FIXTURES / "configuration_bundle.json").read_text(encoding="utf-8")),
    )
    bundle = ConfigurationBundle.model_validate(fixture["bundle"])

    assert bundle.draft.mode == "NON_LIVE"
    assert bundle.content_digest == "7927fe6af47048386cba821f80eb7339db41ff0dc27ecad24187992977a9b365"
    assert canonical_sha256(bundle.draft.model_dump(mode="json")) == bundle.content_digest
