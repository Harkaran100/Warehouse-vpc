from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    EvidenceManifest,
    EvidenceManifestAcknowledgement,
    EvidenceObjectKind,
    EvidenceUploadCompletion,
    EvidenceUploadCompletionAcknowledgement,
    LiveEvidenceFailureCode,
)
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE

_FIXTURE = Path(__file__).parent / "fixtures" / "synchronization.json"


def _fixture() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_FIXTURE.read_text(encoding="utf-8")))


def test_redacted_synchronization_fixtures_are_typed_and_registered() -> None:
    fixture = _fixture()
    event = EventLifecycle.model_validate(fixture["event_lifecycle"])
    acknowledgement = EventLifecycleAcknowledgement.model_validate(
        fixture["event_lifecycle_acknowledgement"]
    )
    manifest = EvidenceManifest.model_validate(fixture["evidence_manifest"])
    manifest_acknowledgement = EvidenceManifestAcknowledgement.model_validate(
        fixture["evidence_manifest_acknowledgement"]
    )
    completion = EvidenceUploadCompletion.model_validate(fixture["upload_completion"])
    completion_acknowledgement = EvidenceUploadCompletionAcknowledgement.model_validate(
        fixture["upload_completion_acknowledgement"]
    )

    assert event.transition_version == 1
    assert acknowledgement.status == "ACCEPTED"
    assert manifest.object_kind is EvidenceObjectKind.EVENT_CLIP
    assert completion.evidence_id == manifest.evidence_id
    assert manifest_acknowledgement.verification_state == "PENDING"
    assert completion_acknowledgement.status == "VERIFIED"
    for name in (
        "event.lifecycle",
        "event.lifecycle_result",
        "evidence.manifest",
        "evidence.manifest_result",
        "evidence.upload_completion",
        "evidence.upload_completion_result",
    ):
        assert TRUST_CONTRACT_CATALOGUE.definition(name) is not None


def test_manifest_rejects_unsafe_or_incomplete_traceability() -> None:
    fixture = _fixture()["evidence_manifest"]
    with pytest.raises(ValidationError, match="exactly one"):
        EvidenceManifest.model_validate(
            {**fixture, "source_asset_id": None, "stream_session_id": None}
        )
    with pytest.raises(ValidationError, match="bounded video/mp4"):
        EvidenceManifest.model_validate({**fixture, "media_type": "video/quicktime"})
    with pytest.raises(ValidationError, match="end must not precede"):
        EvidenceManifest.model_validate(
            {
                **fixture,
                "media_started_at": "2026-08-18T10:00:02Z",
                "media_ended_at": "2026-08-18T10:00:01Z",
            }
        )
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EvidenceManifest.model_validate({**fixture, "local_relative_path": "../escape.mp4"})
    with pytest.raises(ValidationError, match="both ID and digest"):
        EvidenceManifest.model_validate(
            {**fixture, "configuration_bundle_id": "cfg_" + "a" * 32}
        )


def test_event_rejects_ambiguous_source_session_identity() -> None:
    fixture = _fixture()["event_lifecycle"]
    with pytest.raises(ValidationError, match="exactly one"):
        EventLifecycle.model_validate({**fixture, "stream_session_id": "stream_" + "d" * 32})


def test_event_rejects_unproven_or_mismatched_edge_evidence_failure() -> None:
    fixture = _fixture()["event_lifecycle"]
    with pytest.raises(ValidationError, match="failed live evidence requires provenance"):
        EventLifecycle.model_validate(
            {
                **fixture,
                "evidence_status": "FAILED",
                "evidence_failure_code": LiveEvidenceFailureCode.ENCODER_FAILED,
            }
        )
    with pytest.raises(ValidationError, match="awaiting event cannot carry"):
        EventLifecycle.model_validate(
            {
                **fixture,
                "evidence_failure_code": LiveEvidenceFailureCode.ENCODER_FAILED,
            }
        )
