"""P2-028 exact desired-credential convergence tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

from tests.phase2.edge.test_live_execution import _bundle
from warehouse_vpc.contracts.live import (
    CredentialReference,
    FrameSpace,
    SetupSnapshotRequest,
)
from warehouse_vpc.edge.credential_delivery import (
    EdgeCredentialDeliveryService,
    ReceivedCredential,
)
from warehouse_vpc.edge.credential_sync import DesiredCredentialSynchronizer


class _Delivery:
    def __init__(self, versions: list[int]) -> None:
        self.versions = versions
        self.calls: list[tuple[str, str, bool, bool]] = []

    def receive(
        self,
        *,
        credential_id: str,
        camera_id: str,
        refresh: bool = False,
        _lease_already_held: bool = False,
    ) -> ReceivedCredential:
        self.calls.append(
            (credential_id, camera_id, refresh, _lease_already_held)
        )
        return ReceivedCredential(credential_id, self.versions.pop(0), camera_id)


def test_live_sync_refreshes_only_when_local_revision_is_stale() -> None:
    bundle = _bundle()
    delivery = _Delivery([2, 3])
    synchronizer = DesiredCredentialSynchronizer(
        cast(EdgeCredentialDeliveryService, delivery)
    )

    assert synchronizer.synchronize_live(bundle)
    assert [call[2:] for call in delivery.calls] == [
        (False, True),
        (True, True),
    ]


def test_setup_sync_uses_only_authenticated_operation_coordinates() -> None:
    bundle = _bundle()
    semantic = bundle.semantic_configuration
    operation = SetupSnapshotRequest(
        operation_id="op_" + "a" * 32,
        scope=semantic.scope,
        credential=CredentialReference(
            credential_id=semantic.credential.credential_id,
            credential_version=semantic.credential.credential_version,
        ),
        successful_source_test_operation_id="op_" + "b" * 32,
        expected_frame_space=FrameSpace(width=1920, height=1080),
        requested_at=datetime(2026, 8, 26, tzinfo=UTC),
        expires_at=datetime(2026, 8, 26, tzinfo=UTC) + timedelta(minutes=5),
    )
    delivery = _Delivery([semantic.credential.credential_version])
    synchronizer = DesiredCredentialSynchronizer(
        cast(EdgeCredentialDeliveryService, delivery)
    )

    assert synchronizer.synchronize_setup(operation)
    assert delivery.calls == [
        (
            semantic.credential.credential_id,
            semantic.scope.camera_id,
            False,
            True,
        )
    ]
