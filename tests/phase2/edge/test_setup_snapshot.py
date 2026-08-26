"""P2-028 one-shot snapshot capture and verified-delivery tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest

from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.live import (
    CredentialReference,
    FrameSpace,
    SetupOperationTerminalState,
    SetupSnapshotManifest,
    SetupSnapshotManifestAcknowledgement,
    SetupSnapshotRequest,
    SetupSnapshotUploadAcknowledgement,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.edge.live_source import CapturedSetupSnapshot, ProtectedLiveSource
from warehouse_vpc.edge.outbox_sync import EvidenceUploadGrant
from warehouse_vpc.edge.setup_snapshot import (
    ProtectedSetupSnapshotCapture,
    SetupSnapshotAuthorization,
    SetupSnapshotCaptureError,
)

_NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
_EVIDENCE = "evd_" + "a" * 32
_SCOPE = CameraScope(
    organization_id="org_" + "b" * 32,
    facility_id="fac_" + "c" * 32,
    site_agent_id="agent_" + "d" * 32,
    agent_installation_id="inst_" + "e" * 32,
    camera_id="cam_" + "f" * 32,
)


def _request() -> SetupSnapshotRequest:
    return SetupSnapshotRequest(
        operation_id="op_" + "1" * 32,
        scope=_SCOPE,
        credential=CredentialReference(
            credential_id="cred_" + "2" * 32,
            credential_version=3,
        ),
        successful_source_test_operation_id="op_" + "3" * 32,
        expected_frame_space=FrameSpace(width=1280, height=720),
        requested_at=_NOW - timedelta(minutes=1),
        expires_at=_NOW + timedelta(minutes=5),
    )


class _Source:
    def __init__(self, *, frame_space: FrameSpace | None = None) -> None:
        self.calls = 0
        self.frame_space = frame_space or FrameSpace(width=1280, height=720)

    def capture_setup_snapshot(
        self, request: SetupSnapshotRequest
    ) -> CapturedSetupSnapshot:
        assert request == _request()
        self.calls += 1
        return CapturedSetupSnapshot(
            content=b"bounded-jpeg",
            frame_space=self.frame_space,
        )


@dataclass(frozen=True)
class _Grant:
    evidence_id: str
    operation: str = "PUT"
    object_key: str = "synthetic"


class _Transport:
    def __init__(self, *, grant_evidence_id: str = _EVIDENCE) -> None:
        self.grant_evidence_id = grant_evidence_id
        self.authorizations = 0
        self.uploaded: bytes | None = None
        self.completed_version: str | None = None

    def authorize(
        self, request: ContractEnvelope[SetupSnapshotManifest]
    ) -> SetupSnapshotAuthorization:
        self.authorizations += 1
        acknowledgement = ContractEnvelope[
            SetupSnapshotManifestAcknowledgement
        ].create(
            contract_name="live-shadow.setup-snapshot-manifest-result",
            schema_version=1,
            operation=OperationReference(
                kind="live_shadow_setup_snapshot_manifest_result",
                identity="op_" + "4" * 32,
            ),
            scope=request.scope,
            payload=SetupSnapshotManifestAcknowledgement(
                request_message_id=request.message_id,
                setup_operation_id=request.payload.setup_operation_id,
                evidence_id=_EVIDENCE,
            ),
            produced_at=_NOW,
        )
        return SetupSnapshotAuthorization(
            acknowledgement,
            cast(EvidenceUploadGrant, _Grant(self.grant_evidence_id)),
        )

    def upload(self, grant: EvidenceUploadGrant, content: bytes) -> str:
        assert grant.evidence_id == _EVIDENCE
        self.uploaded = content
        return "version-1"

    def complete(
        self, request: ContractEnvelope[SetupSnapshotUploadCompletion]
    ) -> ContractEnvelope[SetupSnapshotUploadAcknowledgement]:
        self.completed_version = request.payload.object_version_id
        return ContractEnvelope[SetupSnapshotUploadAcknowledgement].create(
            contract_name="live-shadow.setup-snapshot-upload-result",
            schema_version=1,
            operation=OperationReference(
                kind="live_shadow_setup_snapshot_upload_result",
                identity="op_" + "5" * 32,
            ),
            scope=request.scope,
            payload=SetupSnapshotUploadAcknowledgement(
                request_message_id=request.message_id,
                setup_operation_id=request.payload.setup_operation_id,
                evidence_id=request.payload.evidence_id,
                object_version_id=request.payload.object_version_id,
            ),
            produced_at=_NOW,
        )


def test_captures_one_jpeg_and_returns_only_verified_evidence_identity() -> None:
    source = _Source()
    transport = _Transport()
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    result = capture.capture(_request())

    assert result.terminal_state is SetupOperationTerminalState.SUCCEEDED
    assert result.evidence_id == _EVIDENCE
    assert source.calls == 1
    assert transport.uploaded == b"bounded-jpeg"
    assert transport.completed_version == "version-1"
    assert "bounded-jpeg" not in repr(result)


def test_rejects_substituted_upload_grant_before_upload() -> None:
    source = _Source()
    transport = _Transport(grant_evidence_id="evd_" + "9" * 32)
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotCaptureError, match="authorization is invalid"):
        capture.capture(_request())
    assert transport.uploaded is None


def test_rejects_changed_frame_space_before_authorization_or_upload() -> None:
    source = _Source(frame_space=FrameSpace(width=640, height=480))
    transport = _Transport()
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotCaptureError, match="setup snapshot is invalid"):
        capture.capture(_request())

    assert source.calls == 1
    assert transport.authorizations == 0
    assert transport.uploaded is None
