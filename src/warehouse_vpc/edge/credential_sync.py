"""Credential convergence for authenticated setup and live desired state."""

from __future__ import annotations

from warehouse_vpc.contracts.live import LiveShadowConfigurationBundle, SetupOperationRequest
from warehouse_vpc.edge.credential_delivery import EdgeCredentialDeliveryService


class DesiredCredentialSynchronizer:
    """Fetch the exact named revision while the caller holds the edge lease."""

    def __init__(self, delivery: EdgeCredentialDeliveryService) -> None:
        self._delivery = delivery

    def synchronize_setup(self, operation: SetupOperationRequest) -> bool:
        return self._synchronize(
            credential_id=operation.credential.credential_id,
            credential_version=operation.credential.credential_version,
            camera_id=operation.scope.camera_id,
        )

    def synchronize_live(self, bundle: LiveShadowConfigurationBundle) -> bool:
        semantic = bundle.semantic_configuration
        return self._synchronize(
            credential_id=semantic.credential.credential_id,
            credential_version=semantic.credential.credential_version,
            camera_id=semantic.scope.camera_id,
        )

    def _synchronize(
        self,
        *,
        credential_id: str,
        credential_version: int,
        camera_id: str,
    ) -> bool:
        received = self._delivery.receive(
            credential_id=credential_id,
            camera_id=camera_id,
            _lease_already_held=True,
        )
        if received.credential_version != credential_version:
            received = self._delivery.receive(
                credential_id=credential_id,
                camera_id=camera_id,
                refresh=True,
                _lease_already_held=True,
            )
        return (
            received.credential_id == credential_id
            and received.credential_version == credential_version
            and received.camera_id == camera_id
        )


__all__ = ["DesiredCredentialSynchronizer"]
