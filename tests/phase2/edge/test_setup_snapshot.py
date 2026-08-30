"""P2-028 one-shot snapshot capture and verified-delivery tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from warehouse_vpc.contracts.canonical import canonical_sha256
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
from warehouse_vpc.edge.installation import EdgeStatePaths
from warehouse_vpc.edge.live_source import CapturedSetupSnapshot, ProtectedLiveSource
from warehouse_vpc.edge.live_state import LiveEdgeState
from warehouse_vpc.edge.outbox_sync import EvidenceUploadGrant
from warehouse_vpc.edge.setup_snapshot import (
    ProtectedSetupSnapshotCapture,
    SetupSnapshotAuthorization,
    SetupSnapshotCaptureError,
    SetupSnapshotDeliveryUnavailable,
)
from warehouse_vpc.edge.store import EdgeOperationalStore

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
    def __init__(
        self,
        *,
        frame_space: FrameSpace | None = None,
        content: bytes = b"bounded-jpeg",
    ) -> None:
        self.calls = 0
        self.frame_space = frame_space or FrameSpace(width=1280, height=720)
        self.content = content

    def capture_setup_snapshot(
        self, request: SetupSnapshotRequest
    ) -> CapturedSetupSnapshot:
        assert request == _request()
        self.calls += 1
        return CapturedSetupSnapshot(
            content=self.content,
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
        self.upload_calls = 0
        self.reconcile_calls = 0
        self.complete_calls = 0
        self.completed_version: str | None = None
        self.reconciled_version: str | None = None
        self.lose_upload_response_once = False
        self.lose_completion_response_once = False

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
        self.upload_calls += 1
        self.uploaded = content
        if self.lose_upload_response_once:
            self.lose_upload_response_once = False
            self.reconciled_version = "version-1"
            raise RuntimeError("synthetic committed PUT response loss")
        return "version-1"

    def reconcile(self, _request: ContractEnvelope[SetupSnapshotManifest]) -> str | None:
        self.reconcile_calls += 1
        return self.reconciled_version

    def complete(
        self, request: ContractEnvelope[SetupSnapshotUploadCompletion]
    ) -> ContractEnvelope[SetupSnapshotUploadAcknowledgement]:
        self.complete_calls += 1
        self.completed_version = request.payload.object_version_id
        self.reconciled_version = request.payload.object_version_id
        if self.lose_completion_response_once:
            self.lose_completion_response_once = False
            raise RuntimeError("synthetic committed completion response loss")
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


def _state(tmp_path: Path, request: SetupSnapshotRequest) -> tuple[LiveEdgeState, Path]:
    paths = EdgeStatePaths.prepare(tmp_path / "edge-state")
    with EdgeOperationalStore(paths.database_path) as store, store.transaction() as tx:
        tx.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, 'PAIRED', 1, ?, ?)""",
            (
                _SCOPE.agent_installation_id,
                _SCOPE.organization_id,
                _SCOPE.facility_id,
                _SCOPE.site_agent_id,
                "2026-08-26T00:00:00Z",
                "2026-08-26T00:00:00Z",
            ),
        )
        tx.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (
                _SCOPE.camera_id,
                _SCOPE.agent_installation_id,
                _SCOPE.organization_id,
                _SCOPE.facility_id,
                "2026-08-26T00:00:00Z",
            ),
        )
    state = LiveEdgeState(EdgeOperationalStore(paths.database_path), now=lambda: _NOW)
    state.begin_setup_operation(
        scope=request.scope,
        operation_id=request.operation_id,
        operation_kind=request.request_kind,
        request_digest=canonical_sha256(request.model_dump(mode="json")),
        requested_at=request.requested_at.isoformat().replace("+00:00", "Z"),
        expires_at=request.expires_at.isoformat().replace("+00:00", "Z"),
    )
    return state, paths.database_path


def _assert_snapshot_bytes_absent(database_path: Path, canary: bytes) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = Path(f"{database_path}{suffix}")
        if candidate.exists():
            assert canary not in candidate.read_bytes()


def test_captures_one_jpeg_and_returns_only_verified_evidence_identity(
    tmp_path: Path,
) -> None:
    source = _Source()
    transport = _Transport()
    request = _request()
    state, _ = _state(tmp_path, request)
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    result = capture.capture(request, state)

    assert result.terminal_state is SetupOperationTerminalState.SUCCEEDED
    assert result.evidence_id == _EVIDENCE
    assert source.calls == 1
    assert transport.uploaded == b"bounded-jpeg"
    assert transport.completed_version == "version-1"
    assert "bounded-jpeg" not in repr(result)
    state.complete_setup_operation(request.operation_id, result=result)
    assert state.setup_snapshot_progress(request.operation_id) is None


def test_terminal_snapshot_deletion_scrubs_media_from_database_and_sidecars(
    tmp_path: Path,
) -> None:
    canary = b"WVPC-P2-028-TERMINAL-SNAPSHOT-CANARY:" + (b"T" * 256)
    source = _Source(content=canary)
    transport = _Transport()
    request = _request()
    state, database_path = _state(tmp_path, request)
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    result = capture.capture(request, state)
    assert canary in database_path.read_bytes()
    state.complete_setup_operation(request.operation_id, result=result)
    state._store.close()

    _assert_snapshot_bytes_absent(database_path, canary)


def test_rejects_substituted_upload_grant_before_upload(tmp_path: Path) -> None:
    source = _Source()
    transport = _Transport(grant_evidence_id="evd_" + "9" * 32)
    request = _request()
    state, _ = _state(tmp_path, request)
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotCaptureError, match="authorization is invalid"):
        capture.capture(request, state)
    assert transport.uploaded is None


def test_rejects_changed_frame_space_before_authorization_or_upload(
    tmp_path: Path,
) -> None:
    source = _Source(frame_space=FrameSpace(width=640, height=480))
    transport = _Transport()
    request = _request()
    state, _ = _state(tmp_path, request)
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotCaptureError, match="setup snapshot is invalid"):
        capture.capture(request, state)

    assert source.calls == 1
    assert transport.authorizations == 0
    assert transport.uploaded is None


def test_put_response_loss_reconciles_same_durable_capture_after_restart(
    tmp_path: Path,
) -> None:
    request = _request()
    state, database_path = _state(tmp_path, request)
    source = _Source()
    transport = _Transport()
    transport.lose_upload_response_once = True
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotDeliveryUnavailable):
        capture.capture(request, state)

    restarted_state = LiveEdgeState(
        EdgeOperationalStore(database_path),
        now=lambda: _NOW,
    )
    restarted_state.recover_after_restart()
    result = capture.capture(request, restarted_state)

    assert result.evidence_id == _EVIDENCE
    assert source.calls == 1
    assert transport.upload_calls == 1
    assert transport.reconcile_calls == 2
    assert transport.complete_calls == 1


def test_completion_response_loss_retries_exact_completion_without_recapture(
    tmp_path: Path,
) -> None:
    request = _request()
    state, database_path = _state(tmp_path, request)
    source = _Source()
    transport = _Transport()
    transport.lose_completion_response_once = True
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )

    with pytest.raises(SetupSnapshotDeliveryUnavailable):
        capture.capture(request, state)

    restarted_state = LiveEdgeState(
        EdgeOperationalStore(database_path),
        now=lambda: _NOW,
    )
    restarted_state.recover_after_restart()
    result = capture.capture(request, restarted_state)

    assert result.evidence_id == _EVIDENCE
    assert source.calls == 1
    assert transport.upload_calls == 1
    assert transport.complete_calls == 2


def test_expired_unresolved_snapshot_progress_deletes_bounded_media(
    tmp_path: Path,
) -> None:
    request = _request()
    state, database_path = _state(tmp_path, request)
    source = _Source()
    transport = _Transport()
    transport.lose_upload_response_once = True
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, source), transport, now=lambda: _NOW
    )
    with pytest.raises(SetupSnapshotDeliveryUnavailable):
        capture.capture(request, state)

    expired_state = LiveEdgeState(
        EdgeOperationalStore(database_path),
        now=lambda: request.expires_at + timedelta(seconds=1),
    )

    assert expired_state.discard_expired_setup_snapshot_progress() == 1
    assert expired_state.setup_snapshot_progress(request.operation_id) is None
    with EdgeOperationalStore(database_path) as store:
        assert store.fetch_one(
            "SELECT state FROM live_setup_operation_receipts WHERE operation_id = ?",
            (request.operation_id,),
        ) == ("INTERRUPTED",)


def test_expired_snapshot_deletion_scrubs_media_from_database_and_sidecars(
    tmp_path: Path,
) -> None:
    canary = b"WVPC-P2-028-EXPIRED-SNAPSHOT-CANARY:" + (b"E" * 256)
    request = _request()
    state, database_path = _state(tmp_path, request)
    transport = _Transport()
    transport.lose_upload_response_once = True
    capture = ProtectedSetupSnapshotCapture(
        cast(ProtectedLiveSource, _Source(content=canary)),
        transport,
        now=lambda: _NOW,
    )
    with pytest.raises(SetupSnapshotDeliveryUnavailable):
        capture.capture(request, state)
    assert canary in database_path.read_bytes()
    state._store.close()

    expired_state = LiveEdgeState(
        EdgeOperationalStore(database_path),
        now=lambda: request.expires_at + timedelta(seconds=1),
    )
    assert expired_state.discard_expired_setup_snapshot_progress() == 1
    expired_state._store.close()

    _assert_snapshot_bytes_absent(database_path, canary)
