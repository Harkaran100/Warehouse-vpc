"""Authenticated setup-snapshot grant and exact-version verification."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta
from typing import Any, cast

import pytest
import sqlalchemy as sa
from botocore.client import BaseClient  # type: ignore[import-untyped]

from tests.phase2.cloud import test_camera_setup_operations as setup
from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator, AgentRequestPolicy
from warehouse_vpc.cloud.object_store import ObjectStoreConfig, S3EvidenceObjectStore
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.cloud.setup_operations import CameraSetupOperationService
from warehouse_vpc.cloud.setup_snapshot_delivery import (
    SetupSnapshotDeliveryError,
    SetupSnapshotDeliveryService,
)
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.live import (
    FrameSpace,
    SetupSnapshotManifest,
    SetupSnapshotUploadCompletion,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope

pytest_plugins = ("tests.phase2.cloud.test_camera_setup_operations",)

_PRINCIPAL = "9" * 64
_OTHER_PRINCIPAL = "8" * 64
_OTHER_AGENT = "agent_" + "8" * 32
_OTHER_INSTALLATION = "inst_" + "8" * 32
_KMS = "arn:aws:kms:us-east-1:123456789012:key/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
_CONTENT = b"synthetic explicit setup snapshot"
_SHA256 = hashlib.sha256(_CONTENT).hexdigest()
_CHECKSUM = base64.b64encode(hashlib.sha256(_CONTENT).digest()).decode("ascii")


class _S3Client:
    head_calls = 0

    def __init__(self) -> None:
        self.versions: list[str] = []
        self.list_calls = 0

    def generate_presigned_url(self, _method: str, **_kwargs: Any) -> str:
        return (
            "https:"
            "//synthetic-bucket.s3.us-east-1.amazonaws.com/"
            "evidence/v1/synthetic?X-Amz-Signature=withheld"
        )

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.head_calls += 1
        return {
            "VersionId": kwargs["VersionId"],
            "ContentLength": len(_CONTENT),
            "ContentType": "image/jpeg",
            "ChecksumSHA256": _CHECKSUM,
            "Metadata": {
                "evidence-id": self.evidence_id,
                "expected-byte-size": str(len(_CONTENT)),
                "sha256": _CHECKSUM,
            },
            "ServerSideEncryption": "aws:kms",
            "SSEKMSKeyId": _KMS,
        }

    def list_object_versions(self, **_kwargs: Any) -> dict[str, Any]:
        self.list_calls += 1
        return {
            "Versions": [
                {
                    "Key": (
                        f"evidence/v1/{setup.ORG}/{setup.FAC}/"
                        f"{setup.CAMERA}/{self.evidence_id}"
                    ),
                    "VersionId": version_id,
                }
                for version_id in self.versions
            ],
            "IsTruncated": False,
        }

    evidence_id = ""


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-snapshot-manifest",
                schema_versions=(1,),
            ),
            AdvertisedContractSupport(
                contract_name="live-shadow.setup-snapshot-upload-completion",
                schema_versions=(1,),
            ),
        ),
    )


def _scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=setup.ORG,
        facility_id=setup.FAC,
        site_agent_id=setup.AGENT,
        agent_installation_id=setup.INSTALLATION,
    )


def _other_scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=setup.ORG,
        facility_id=setup.FAC,
        site_agent_id=_OTHER_AGENT,
        agent_installation_id=_OTHER_INSTALLATION,
    )


def _pair(store: CloudRepositoryStore) -> None:
    certificate_arn = f"arn:aws:iot:us-east-1:123456789012:cert/{_PRINCIPAL}"
    with store.pairing_transaction() as connection:
        connection.execute(
            sa.insert(pairing_challenges).values(
                challenge_digest="a" * 64,
                organization_id=setup.ORG,
                facility_id=setup.FAC,
                site_agent_id=setup.AGENT,
                created_by_user_id=setup.USER,
                status="CONFIRMED",
                expires_at=setup.NOW + timedelta(minutes=15),
                agent_installation_id=setup.INSTALLATION,
                certificate_signing_request="synthetic-csr",
                confirmation_expires_at=setup.NOW + timedelta(minutes=15),
                device_certificate="synthetic-certificate",
                control_endpoint="synthetic.iot.example.test",
                certificate_principal=_PRINCIPAL,
                certificate_arn=certificate_arn,
                transport_state="ISSUED",
                created_at=setup.NOW - timedelta(minutes=1),
                updated_at=setup.NOW - timedelta(minutes=1),
            )
        )
        connection.execute(
            sa.insert(agent_device_certificates).values(
                certificate_principal=_PRINCIPAL,
                certificate_arn=certificate_arn,
                agent_installation_id=setup.INSTALLATION,
                status="ACTIVE",
            )
        )


def _pair_other_installation(store: CloudRepositoryStore) -> None:
    certificate_arn = (
        f"arn:aws:iot:us-east-1:123456789012:cert/{_OTHER_PRINCIPAL}"
    )
    with store.pairing_transaction() as connection:
        connection.execute(
            sa.insert(metadata.tables["site_agents"]).values(
                site_agent_id=_OTHER_AGENT,
                organization_id=setup.ORG,
                facility_id=setup.FAC,
                display_name="Other agent",
            )
        )
        connection.execute(
            sa.insert(metadata.tables["agent_installations"]).values(
                agent_installation_id=_OTHER_INSTALLATION,
                organization_id=setup.ORG,
                facility_id=setup.FAC,
                site_agent_id=_OTHER_AGENT,
                pairing_state="PAIRED",
            )
        )
        connection.execute(
            sa.insert(pairing_challenges).values(
                challenge_digest="b" * 64,
                organization_id=setup.ORG,
                facility_id=setup.FAC,
                site_agent_id=_OTHER_AGENT,
                created_by_user_id=setup.USER,
                status="CONFIRMED",
                expires_at=setup.NOW + timedelta(minutes=15),
                agent_installation_id=_OTHER_INSTALLATION,
                certificate_signing_request="synthetic-other-csr",
                confirmation_expires_at=setup.NOW + timedelta(minutes=15),
                device_certificate="synthetic-other-certificate",
                control_endpoint="synthetic.iot.example.test",
                certificate_principal=_OTHER_PRINCIPAL,
                certificate_arn=certificate_arn,
                transport_state="ISSUED",
                created_at=setup.NOW - timedelta(minutes=1),
                updated_at=setup.NOW - timedelta(minutes=1),
            )
        )
        connection.execute(
            sa.insert(agent_device_certificates).values(
                certificate_principal=_OTHER_PRINCIPAL,
                certificate_arn=certificate_arn,
                agent_installation_id=_OTHER_INSTALLATION,
                status="ACTIVE",
            )
        )


def test_setup_snapshot_authorizes_and_verifies_only_the_pending_exact_operation(
    store: CloudRepositoryStore,
) -> None:
    _pair(store)
    operations = CameraSetupOperationService(store, now=lambda: setup.NOW)
    source = operations.request_source_test(
        session=setup._session(),
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        camera_id=setup.CAMERA,
        operation_id=setup.SOURCE_OPERATION,
    )
    operations.record_result(
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        result=setup._source_success(source),
    )
    snapshot = operations.request_setup_snapshot(
        session=setup._session(),
        scope=setup._scope(),
        agent_installation_id=setup.INSTALLATION,
        camera_id=setup.CAMERA,
        operation_id=setup.SNAPSHOT_OPERATION,
        successful_source_test_operation_id=source.operation_id,
    )
    client = _S3Client()
    objects = S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket="warehouse-vpc-synthetic-evidence",
            region="us-east-1",
            kms_key_arn=_KMS,
        ),
        client=cast(BaseClient, client),
        now=lambda: setup.NOW,
    )
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2),
            maximum_future_skew=timedelta(seconds=10),
        ),
        now=lambda: setup.NOW,
    )
    service = SetupSnapshotDeliveryService(
        store, authenticator, objects, now=lambda: setup.NOW
    )
    manifest = ContractEnvelope[SetupSnapshotManifest].create(
        contract_name="live-shadow.setup-snapshot-manifest",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_manifest",
            identity="op_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        ),
        scope=_scope(),
        payload=SetupSnapshotManifest(
            setup_operation_id=snapshot.operation_id,
            camera_id=setup.CAMERA,
            frame_space=FrameSpace(width=1920, height=1080),
            byte_size=len(_CONTENT),
            sha256=_SHA256,
            correlation_id="corr_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
            advertisement=_advertisement(),
        ),
        produced_at=setup.NOW,
        message_id="msg_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
    )

    conflicting_manifest = ContractEnvelope[SetupSnapshotManifest].create(
        contract_name="live-shadow.setup-snapshot-manifest",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_manifest",
            identity="op_77777777777777777777777777777777",
        ),
        scope=_scope(),
        payload=manifest.payload.model_copy(
            update={"frame_space": FrameSpace(width=1280, height=720)}
        ),
        produced_at=setup.NOW,
        message_id="msg_77777777777777777777777777777777",
    )
    with pytest.raises(
        SetupSnapshotDeliveryError,
        match="setup snapshot frame space conflicts",
    ):
        service.authorize(
            certificate_principal=_PRINCIPAL,
            mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
            request=conflicting_manifest,
        )

    authorization = service.authorize(
        certificate_principal=_PRINCIPAL,
        mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
        request=manifest,
    )
    client.evidence_id = authorization.acknowledgement.payload.evidence_id
    assert authorization.upload_grant.object_key.endswith(client.evidence_id)

    assert (
        service.reconcile(
            certificate_principal=_PRINCIPAL,
            mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
            request=manifest,
        )
        is None
    )
    client.versions = ["synthetic-version-1", "synthetic-version-2"]
    with pytest.raises(
        SetupSnapshotDeliveryError,
        match="reconciliation is unavailable",
    ):
        service.reconcile(
            certificate_principal=_PRINCIPAL,
            mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
            request=manifest,
        )
    client.versions = ["synthetic-version-1"]
    assert service.reconcile(
        certificate_principal=_PRINCIPAL,
        mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
        request=manifest,
    ) == "synthetic-version-1"
    completion = ContractEnvelope[SetupSnapshotUploadCompletion].create(
        contract_name="live-shadow.setup-snapshot-upload-completion",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_upload_completion",
            identity="op_ffffffffffffffffffffffffffffffff",
        ),
        scope=_scope(),
        payload=SetupSnapshotUploadCompletion(
            setup_operation_id=snapshot.operation_id,
            evidence_id=client.evidence_id,
            camera_id=setup.CAMERA,
            object_version_id="synthetic-version-1",
            correlation_id="corr_ffffffffffffffffffffffffffffffff",
            advertisement=_advertisement(),
        ),
        produced_at=setup.NOW,
        message_id="msg_ffffffffffffffffffffffffffffffff",
    )

    acknowledged = service.complete(
        certificate_principal=_PRINCIPAL,
        mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
        request=completion,
    )
    repeated = service.complete(
        certificate_principal=_PRINCIPAL,
        mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
        request=completion,
    )

    assert acknowledged.payload.evidence_id == client.evidence_id
    assert acknowledged.payload.object_version_id == "synthetic-version-1"
    assert repeated.payload.evidence_id == acknowledged.payload.evidence_id
    assert repeated.payload.object_version_id == acknowledged.payload.object_version_id
    client.versions = ["synthetic-version-1", "synthetic-version-2"]
    assert service.reconcile(
        certificate_principal=_PRINCIPAL,
        mqtt_topic=f"warehouse-vpc/v1/{setup.INSTALLATION}/requests",
        request=manifest,
    ) == "synthetic-version-1"
    with store.transaction(setup._scope()) as transaction:
        persisted = transaction.evidence.get(client.evidence_id)
    assert persisted.object_version_id == "synthetic-version-1"
    assert persisted.verification_state.value == "VERIFIED"

    _pair_other_installation(store)
    substituted_manifest = ContractEnvelope[SetupSnapshotManifest].create(
        contract_name="live-shadow.setup-snapshot-manifest",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_manifest",
            identity="op_" + "6" * 32,
        ),
        scope=_other_scope(),
        payload=manifest.payload.model_copy(
            update={"correlation_id": "corr_" + "6" * 32}
        ),
        produced_at=setup.NOW,
        message_id="msg_" + "6" * 32,
    )
    with pytest.raises(
        SetupSnapshotDeliveryError,
        match="operation is unavailable",
    ):
        service.reconcile(
            certificate_principal=_OTHER_PRINCIPAL,
            mqtt_topic=f"warehouse-vpc/v1/{_OTHER_INSTALLATION}/requests",
            request=substituted_manifest,
        )
    substituted = ContractEnvelope[SetupSnapshotUploadCompletion].create(
        contract_name="live-shadow.setup-snapshot-upload-completion",
        schema_version=1,
        operation=OperationReference(
            kind="live_shadow_setup_snapshot_upload_completion",
            identity="op_88888888888888888888888888888888",
        ),
        scope=_other_scope(),
        payload=SetupSnapshotUploadCompletion(
            setup_operation_id=snapshot.operation_id,
            evidence_id=client.evidence_id,
            camera_id=setup.CAMERA,
            object_version_id="synthetic-version-1",
            correlation_id="corr_88888888888888888888888888888888",
            advertisement=_advertisement(),
        ),
        produced_at=setup.NOW,
        message_id="msg_88888888888888888888888888888888",
    )

    with pytest.raises(
        SetupSnapshotDeliveryError,
        match="setup snapshot operation is unavailable",
    ):
        service.complete(
            certificate_principal=_OTHER_PRINCIPAL,
            mqtt_topic=f"warehouse-vpc/v1/{_OTHER_INSTALLATION}/requests",
            request=substituted,
        )
    assert client.head_calls == 4
