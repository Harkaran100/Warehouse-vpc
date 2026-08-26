from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    UpgradeRequired,
)
from warehouse_vpc.contracts.configuration import (
    ConfigurationAcknowledgement,
    ConfigurationAcknowledgementResponse,
    ConfigurationBundle,
    ConfigurationCompatibility,
    ConfigurationDelivery,
    ConfigurationDraft,
    ConfigurationNoChange,
    ConfigurationPollRequest,
    ConfigurationPollResponse,
    ConfigurationUpgradeRequired,
)
from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialDeliveryResponse,
    CredentialLifecycleRequest,
    CredentialLifecycleResponse,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge import configuration as configuration_module
from warehouse_vpc.edge.configuration import EdgeConfigurationService
from warehouse_vpc.edge.configuration_acknowledgement import (
    EdgeConfigurationAcknowledgementError,
    EdgeConfigurationAcknowledgementService,
)
from warehouse_vpc.edge.credential_delivery import (
    EdgeCredentialDeliveryError,
    EdgeCredentialDeliveryService,
)
from warehouse_vpc.edge.credential_lifecycle import (
    EdgeCredentialLifecycleError,
    EdgeCredentialLifecycleService,
)
from warehouse_vpc.edge.installation import EdgeInstallation
from warehouse_vpc.edge.local_secrets import LocalSecretPurpose, LocalSecretRef
from warehouse_vpc.edge.store import EdgeOperationalStore

NOW = datetime(2026, 8, 18, 18, 0, tzinfo=UTC)
ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT = "agent_cccccccccccccccccccccccccccccccc"
CAMERA = "cam_dddddddddddddddddddddddddddddddd"
CREDENTIAL = "cred_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
OTHER_CAMERA = "cam_ffffffffffffffffffffffffffffffff"


def _advertisement(*, supported: bool = True, capable: bool = True) -> AgentCapabilityAdvertisement:
    versions = (1,) if supported else (2,)
    capabilities = ("configuration.non-live",) if capable else ()
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="configuration.acknowledgement", schema_versions=(1,)
            ),
            AdvertisedContractSupport(
                contract_name="configuration.acknowledgement_result", schema_versions=(1,)
            ),
            AdvertisedContractSupport(contract_name="configuration.bundle", schema_versions=versions),
            AdvertisedContractSupport(contract_name="configuration.poll", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="configuration.poll_result", schema_versions=(1,)
            ),
        ),
        capabilities=capabilities,
    )


def _paired_installation(tmp_path: Path) -> tuple[EdgeInstallation, AgentInstallationScope]:
    installation = EdgeInstallation.bootstrap(tmp_path / "edge-state")
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """UPDATE agent_installations
               SET organization_id = ?, facility_id = ?, site_agent_id = ?,
                   pairing_state = 'PAIRED', updated_at = ?
               WHERE agent_installation_id = ?""",
            (ORG, FAC, AGENT, NOW.isoformat(), installation.record.installation_id),
        )
    installation = EdgeInstallation.inspect(installation.paths.root)
    return installation, AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=installation.record.installation_id,
    )


def _bundle(
    scope: AgentInstallationScope,
    *,
    version: int = 1,
    camera_ids: tuple[str, ...] = (),
    capabilities: tuple[str, ...] = ("configuration.non-live",),
) -> ConfigurationBundle:
    draft = ConfigurationDraft(
        scope=scope,
        compatibility=ConfigurationCompatibility(
            minimum_schema_version=1,
            maximum_schema_version=1,
            required_capabilities=capabilities,
        ),
        camera_ids=camera_ids,
    )
    return ConfigurationBundle(
        configuration_bundle_id="cfg_" + f"{version:x}" * 32,
        configuration_version=version,
        content_digest=draft.content_digest,
        draft=draft,
    )


type _Handler = Callable[
    [ContractEnvelope[ConfigurationPollRequest]], ContractEnvelope[ConfigurationPollResponse]
]


class _Transport:
    def __init__(self, handler: _Handler) -> None:
        self._handler = handler
        self.requests: list[ContractEnvelope[ConfigurationPollRequest]] = []

    def poll(
        self, request: ContractEnvelope[ConfigurationPollRequest]
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        self.requests.append(request)
        return self._handler(request)


class _AcknowledgementTransport:
    def __init__(self) -> None:
        self.requests: list[ContractEnvelope[ConfigurationAcknowledgement]] = []
        self.drop_next_response = True

    def acknowledge(
        self, request: ContractEnvelope[ConfigurationAcknowledgement]
    ) -> ContractEnvelope[ConfigurationAcknowledgementResponse]:
        self.requests.append(request)
        if self.drop_next_response:
            self.drop_next_response = False
            raise TimeoutError("simulated lost acknowledgement response")
        return ContractEnvelope[ConfigurationAcknowledgementResponse].create(
            contract_name="configuration.acknowledgement_result",
            schema_version=1,
            operation=OperationReference(
                kind="configuration_acknowledgement_result",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=request.scope,
            payload=ConfigurationAcknowledgementResponse(
                request_message_id=request.message_id,
                outbox_item_id=request.payload.outbox_item_id,
            ),
            produced_at=NOW,
        )


class _CredentialTransport:
    def __init__(self) -> None:
        self.requests: list[ContractEnvelope[CredentialDeliveryRequest]] = []
        self.drop_first = True
        self.version = 1

    def deliver(
        self, request: ContractEnvelope[CredentialDeliveryRequest]
    ) -> CredentialDeliveryResponse:
        assert isinstance(request.scope, AgentInstallationScope)
        self.requests.append(request)
        if self.drop_first:
            self.drop_first = False
            raise TimeoutError("lost response")
        return CredentialDeliveryResponse(
            request_message_id=request.message_id,
            credential_id=CREDENTIAL,
            credential_version=self.version,
            camera_id=CAMERA,
            scope=request.scope,
            secret_payload=base64.b64encode(
                b'{"rtsp_uri":"rtsp://canary@camera.test/live"}'
            ).decode(),
        )


class _CameraReflectingCredentialTransport:
    def deliver(
        self, request: ContractEnvelope[CredentialDeliveryRequest]
    ) -> CredentialDeliveryResponse:
        assert isinstance(request.scope, AgentInstallationScope)
        return CredentialDeliveryResponse(
            request_message_id=request.message_id,
            credential_id=request.payload.credential_id,
            credential_version=1,
            camera_id=request.payload.camera_id,
            scope=request.scope,
            secret_payload=base64.b64encode(b'{"synthetic":"camera-secret"}').decode(),
        )


class _SecretStore:
    def __init__(self) -> None:
        self.values: dict[LocalSecretRef, bytes] = {}
        self.fail_after_write_once = False
        self.fail_after_remove_once = False

    def read(self, reference: LocalSecretRef) -> bytes | None:
        return self.values.get(reference)

    def replace(self, reference: LocalSecretRef, value: bytes) -> None:
        self.values[reference] = value
        if self.fail_after_write_once:
            self.fail_after_write_once = False
            raise OSError("simulated interruption after protected write")

    def remove(self, reference: LocalSecretRef) -> bool:
        removed = self.values.pop(reference, None) is not None
        if self.fail_after_remove_once:
            self.fail_after_remove_once = False
            raise OSError("simulated interruption after protected removal")
        return removed


class _CredentialLifecycleTransport:
    def __init__(self, status: str = "REVOKED", version: int | None = None) -> None:
        self.status = status
        self.version = version
        self.requests: list[ContractEnvelope[CredentialLifecycleRequest]] = []

    def reconcile(
        self, request: ContractEnvelope[CredentialLifecycleRequest]
    ) -> CredentialLifecycleResponse:
        self.requests.append(request)
        assert isinstance(request.scope, AgentInstallationScope)
        return CredentialLifecycleResponse(
            request_message_id=request.message_id,
            credential_id=CREDENTIAL,
            camera_id=CAMERA,
            scope=request.scope,
            status=self.status,  # type: ignore[arg-type]
            credential_version=self.version,
        )


def _response(
    request: ContractEnvelope[ConfigurationPollRequest],
    scope: AgentInstallationScope,
    result: ConfigurationNoChange | ConfigurationDelivery | ConfigurationUpgradeRequired,
) -> ContractEnvelope[ConfigurationPollResponse]:
    return ContractEnvelope[ConfigurationPollResponse].create(
        contract_name="configuration.poll_result",
        schema_version=1,
        operation=OperationReference(
            kind="configuration_poll_result",
            identity=new_identity(IdentityKind.OPERATION),
        ),
        scope=scope,
        payload=ConfigurationPollResponse(
            request_message_id=request.message_id,
            result=result,
        ),
        produced_at=NOW,
    )


def _tampered_response(
    request: ContractEnvelope[ConfigurationPollRequest],
    scope: AgentInstallationScope,
    bundle: ConfigurationBundle,
) -> ContractEnvelope[ConfigurationPollResponse]:
    valid = _response(
        request,
        scope,
        ConfigurationDelivery(bundle=bundle, bundle_digest=canonical_sha256(bundle.as_json())),
    )
    tampered_delivery = ConfigurationDelivery.model_construct(
        status="BUNDLE",
        bundle=bundle,
        bundle_digest="0" * 64,
    )
    return valid.model_copy(
        update={"payload": valid.payload.model_copy(update={"result": tampered_delivery})}
    )


def test_apply_is_transactional_durable_and_next_poll_advertises_exact_active_digest(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    bundle = _bundle(scope)

    def handler(
        request: ContractEnvelope[ConfigurationPollRequest],
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        if request.payload.active_configuration is None:
            return _response(
                request,
                scope,
                ConfigurationDelivery(bundle=bundle, bundle_digest=canonical_sha256(bundle.as_json())),
            )
        return _response(request, scope, ConfigurationNoChange())

    transport = _Transport(handler)
    service = EdgeConfigurationService(installation, transport, _advertisement(), now=lambda: NOW)
    applied = service.poll_and_apply()

    assert applied.status == "APPLIED"
    assert applied.active_configuration is not None
    assert applied.active_configuration.configuration_bundle_id == bundle.configuration_bundle_id
    assert applied.outbox_item_id is not None
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT state FROM outbox_operations") == ("PENDING",)
    restarted = EdgeInstallation.inspect(installation.paths.root)
    repeated = EdgeConfigurationService(restarted, transport, _advertisement(), now=lambda: NOW)
    no_change = repeated.poll_and_apply()
    assert no_change.status == "NO_CHANGE"
    assert transport.requests[1].payload.active_configuration == applied.active_configuration


def test_applied_configuration_acknowledgement_retries_one_stable_durable_outbox_effect(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    bundle = _bundle(scope)
    poller = EdgeConfigurationService(
        installation,
        _Transport(
            lambda request: _response(
                request,
                scope,
                ConfigurationDelivery(bundle=bundle, bundle_digest=canonical_sha256(bundle.as_json())),
            )
        ),
        _advertisement(),
        now=lambda: NOW,
    )
    applied = poller.poll_and_apply()
    transport = _AcknowledgementTransport()
    acknowledger = EdgeConfigurationAcknowledgementService(
        installation,
        transport,
        now=lambda: NOW,
    )
    outbox = acknowledger.enqueue_application_result(applied)
    assert outbox is not None
    assert outbox.outbox_item_id == applied.outbox_item_id
    assert outbox.acknowledgement.prior_active_configuration is None
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (1,)

    with pytest.raises(EdgeConfigurationAcknowledgementError, match="unavailable"):
        acknowledger.deliver(outbox.outbox_item_id)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state FROM outbox_operations WHERE outbox_item_id = ?",
            (outbox.outbox_item_id,),
        ) == ("PENDING",)

    delivered = acknowledger.deliver(outbox.outbox_item_id)
    assert delivered.acknowledged is True
    assert len(transport.requests) == 2
    assert transport.requests[0].payload == transport.requests[1].payload
    assert transport.requests[0].operation.identity == transport.requests[1].operation.identity
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state FROM outbox_operations WHERE outbox_item_id = ?",
            (outbox.outbox_item_id,),
        ) == ("ACKNOWLEDGED",)


def test_credential_delivery_retries_lost_response_with_one_stable_operation(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (CAMERA, scope.agent_installation_id, ORG, FAC, NOW.isoformat()),
        )
    transport = _CredentialTransport()
    secrets = _SecretStore()
    service = EdgeCredentialDeliveryService(
        installation,
        transport,
        secrets,
        _advertisement(),
        now=lambda: NOW,
    )

    with pytest.raises(EdgeCredentialDeliveryError, match="transport is unavailable"):
        service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)
    received = service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)

    assert received.credential_version == 1
    assert len(transport.requests) == 2
    assert transport.requests[0].operation.identity == transport.requests[1].operation.identity
    assert transport.requests[0].payload == transport.requests[1].payload
    assert secrets.read(
        LocalSecretRef(installation.record.installation_id, LocalSecretPurpose.RTSP_CREDENTIAL)
    ) == b'{"rtsp_uri":"rtsp://canary@camera.test/live"}'
    assert service.receive(credential_id=CREDENTIAL, camera_id=CAMERA) == received
    assert len(transport.requests) == 2
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state, received_version FROM credential_delivery_requests"
        ) == ("RECEIVED", 1)


def test_first_authenticated_credential_provisions_only_one_camera_before_secret_write(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    secrets = _SecretStore()
    service = EdgeCredentialDeliveryService(
        installation,
        _CameraReflectingCredentialTransport(),
        secrets,
        _advertisement(),
        now=lambda: NOW,
    )

    received = service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)
    reference = LocalSecretRef(
        scope.agent_installation_id, LocalSecretPurpose.RTSP_CREDENTIAL
    )
    protected_before = secrets.read(reference)

    assert received.camera_id == CAMERA
    assert protected_before == b'{"synthetic":"camera-secret"}'
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT camera_id FROM cameras WHERE agent_installation_id = ?",
            (scope.agent_installation_id,),
        ) == (CAMERA,)

    with pytest.raises(EdgeCredentialDeliveryError, match="camera binding conflicts"):
        service.receive(credential_id=CREDENTIAL, camera_id=OTHER_CAMERA)
    assert secrets.read(reference) == protected_before
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM cameras") == (1,)


def test_first_camera_binding_survives_keychain_failure_and_blocks_another_camera(
    tmp_path: Path,
) -> None:
    installation, _scope = _paired_installation(tmp_path)
    secrets = _SecretStore()
    secrets.fail_after_write_once = True
    service = EdgeCredentialDeliveryService(
        installation,
        _CameraReflectingCredentialTransport(),
        secrets,
        _advertisement(),
        now=lambda: NOW,
    )

    with pytest.raises(
        EdgeCredentialDeliveryError, match="local protection is unavailable"
    ):
        service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT camera_id FROM cameras") == (CAMERA,)

    with pytest.raises(EdgeCredentialDeliveryError, match="camera binding conflicts"):
        service.receive(credential_id=CREDENTIAL, camera_id=OTHER_CAMERA)
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM cameras") == (1,)


def test_credential_delivery_recovers_after_protected_write_before_local_receipt(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO cameras(
                   camera_id, agent_installation_id, organization_id, facility_id,
                   schema_version, created_at
               ) VALUES (?, ?, ?, ?, 1, ?)""",
            (CAMERA, scope.agent_installation_id, ORG, FAC, NOW.isoformat()),
        )
    transport = _CredentialTransport()
    transport.drop_first = False
    secrets = _SecretStore()
    secrets.fail_after_write_once = True
    service = EdgeCredentialDeliveryService(
        installation,
        transport,
        secrets,
        _advertisement(),
        now=lambda: NOW,
    )

    with pytest.raises(EdgeCredentialDeliveryError, match="local protection is unavailable"):
        service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)
    recovered = service.receive(credential_id=CREDENTIAL, camera_id=CAMERA)

    assert recovered.credential_version == 1
    assert len(transport.requests) == 2
    assert transport.requests[0].operation.identity == transport.requests[1].operation.identity
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM credential_metadata") == (1,)
        assert store.fetch_one(
            "SELECT state, received_version FROM credential_delivery_requests"
        ) == ("RECEIVED", 1)


def test_credential_revocation_removes_keychain_then_recovers_its_local_receipt(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO cameras(camera_id, agent_installation_id, organization_id, facility_id,
               schema_version, created_at) VALUES (?, ?, ?, ?, 1, ?)""",
            (CAMERA, scope.agent_installation_id, ORG, FAC, NOW.isoformat()),
        )
        transaction.execute(
            """INSERT INTO credential_metadata(credential_id, credential_version, agent_installation_id,
               organization_id, facility_id, camera_id, status, received_at, updated_at, schema_version)
               VALUES (?, 1, ?, ?, ?, ?, 'RECEIVED', ?, ?, 1)""",
            (CREDENTIAL, scope.agent_installation_id, ORG, FAC, CAMERA, NOW.isoformat(), NOW.isoformat()),
        )
    secrets = _SecretStore()
    reference = LocalSecretRef(scope.agent_installation_id, LocalSecretPurpose.RTSP_CREDENTIAL)
    secrets.replace(reference, b'{"rtsp_uri":"rtsp://canary@camera.test/live"}')
    secrets.fail_after_remove_once = True
    delivery = EdgeCredentialDeliveryService(
        installation, _CredentialTransport(), secrets, _advertisement(), now=lambda: NOW
    )
    lifecycle_transport = _CredentialLifecycleTransport()
    service = EdgeCredentialLifecycleService(
        installation, lifecycle_transport, delivery, secrets, _advertisement(), now=lambda: NOW
    )

    with pytest.raises(EdgeCredentialLifecycleError, match="local protection"):
        service.reconcile(credential_id=CREDENTIAL, camera_id=CAMERA)
    recovered = service.reconcile(credential_id=CREDENTIAL, camera_id=CAMERA)

    assert recovered.status == "REVOKED"
    assert secrets.read(reference) is None
    assert lifecycle_transport.requests[0].operation.identity == lifecycle_transport.requests[1].operation.identity
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT status FROM credential_metadata") == ("REMOVED",)
        assert store.fetch_one(
            "SELECT state, result_status, result_version FROM credential_lifecycle_requests"
        ) == ("COMPLETED", "REVOKED", None)


def test_credential_lifecycle_refreshes_only_a_newer_authoritative_version(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    with EdgeOperationalStore(installation.paths.database_path) as store, store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO cameras(camera_id, agent_installation_id, organization_id, facility_id,
               schema_version, created_at) VALUES (?, ?, ?, ?, 1, ?)""",
            (CAMERA, scope.agent_installation_id, ORG, FAC, NOW.isoformat()),
        )
        transaction.execute(
            """INSERT INTO credential_metadata(credential_id, credential_version, agent_installation_id,
               organization_id, facility_id, camera_id, status, received_at, updated_at, schema_version)
               VALUES (?, 1, ?, ?, ?, ?, 'RECEIVED', ?, ?, 1)""",
            (CREDENTIAL, scope.agent_installation_id, ORG, FAC, CAMERA, NOW.isoformat(), NOW.isoformat()),
        )
    secrets = _SecretStore()
    transport = _CredentialTransport()
    transport.drop_first = False
    transport.version = 2
    delivery = EdgeCredentialDeliveryService(
        installation, transport, secrets, _advertisement(), now=lambda: NOW
    )
    lifecycle = EdgeCredentialLifecycleService(
        installation,
        _CredentialLifecycleTransport(status="ACTIVE", version=2),
        delivery,
        secrets,
        _advertisement(),
        now=lambda: NOW,
    )

    result = lifecycle.reconcile(credential_id=CREDENTIAL, camera_id=CAMERA)

    assert result == type(result)(CREDENTIAL, CAMERA, "ACTIVE", 2)
    assert len(transport.requests) == 1
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT MAX(credential_version) FROM credential_metadata WHERE status = 'RECEIVED'"
        ) == (2,)


def test_tamper_wrong_scope_unsupported_and_missing_reference_preserve_prior_bundle(
    tmp_path: Path,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    first = _bundle(scope)
    second = _bundle(scope, version=2)
    other_scope = scope.model_copy(update={"facility_id": "fac_eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"})
    responses: list[_Handler] = [
        lambda request: _response(
            request,
            scope,
            ConfigurationDelivery(bundle=first, bundle_digest=canonical_sha256(first.as_json())),
        ),
        lambda request: _tampered_response(request, scope, second),
        lambda request: _response(
            request,
            other_scope,
            ConfigurationNoChange(),
        ),
        lambda request: _response(
            request,
            scope,
            ConfigurationUpgradeRequired(
                compatibility=UpgradeRequired(
                    contract_name="configuration.bundle",
                    error=SafeContractError.create(
                        ErrorCode.UNSUPPORTED_SCHEMA, request.payload.correlation_id
                    ),
                )
            ),
        ),
        lambda request: _response(
            request,
            scope,
            ConfigurationDelivery(
                bundle=_bundle(scope, version=3, camera_ids=(CAMERA,)),
                bundle_digest=canonical_sha256(_bundle(scope, version=3, camera_ids=(CAMERA,)).as_json()),
            ),
        ),
    ]

    def handler(
        request: ContractEnvelope[ConfigurationPollRequest],
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        current = responses.pop(0)
        return current(request)

    service = EdgeConfigurationService(installation, _Transport(handler), _advertisement(), now=lambda: NOW)
    assert service.poll_and_apply().status == "APPLIED"
    for expected in (
        ErrorCode.INTEGRITY_CONFLICT,
        ErrorCode.FORBIDDEN,
        ErrorCode.UNSUPPORTED_SCHEMA,
        ErrorCode.NOT_FOUND,
    ):
        rejected = service.poll_and_apply()
        assert rejected.status == "REJECTED"
        assert rejected.error is not None and rejected.error.code is expected
        assert rejected.active_configuration is not None
        assert rejected.active_configuration.configuration_bundle_id == first.configuration_bundle_id


def test_crash_before_commit_leaves_no_partial_bundle_or_pointer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    bundle = _bundle(scope)
    transport = _Transport(
        lambda request: _response(
            request,
            scope,
            ConfigurationDelivery(bundle=bundle, bundle_digest=canonical_sha256(bundle.as_json())),
        )
    )
    service = EdgeConfigurationService(installation, transport, _advertisement(), now=lambda: NOW)
    monkeypatch.setattr(
        configuration_module,
        "_before_configuration_apply_commit",
        lambda: (_ for _ in ()).throw(RuntimeError("synthetic interruption")),
    )
    with pytest.raises(Exception, match="configuration could not be applied"):
        service.poll_and_apply()

    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM configuration_bundles") == (0,)
        assert store.fetch_one("SELECT COUNT(*) FROM bundle_pointers") == (0,)
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations") == (0,)


def test_crash_during_replacement_retains_the_complete_prior_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation, scope = _paired_installation(tmp_path)
    first = _bundle(scope)
    second = _bundle(scope, version=2)
    bundles = [first, second]

    def handler(
        request: ContractEnvelope[ConfigurationPollRequest],
    ) -> ContractEnvelope[ConfigurationPollResponse]:
        bundle = bundles.pop(0)
        return _response(
            request,
            scope,
            ConfigurationDelivery(bundle=bundle, bundle_digest=canonical_sha256(bundle.as_json())),
        )

    service = EdgeConfigurationService(installation, _Transport(handler), _advertisement(), now=lambda: NOW)
    assert service.poll_and_apply().active_configuration is not None
    monkeypatch.setattr(
        configuration_module,
        "_before_configuration_apply_commit",
        lambda: (_ for _ in ()).throw(RuntimeError("synthetic interruption")),
    )
    with pytest.raises(Exception, match="configuration could not be applied"):
        service.poll_and_apply()

    active = EdgeConfigurationService(
        EdgeInstallation.inspect(installation.paths.root),
        _Transport(lambda request: _response(request, scope, ConfigurationNoChange())),
        _advertisement(),
        now=lambda: NOW,
    ).poll_and_apply()
    assert active.status == "NO_CHANGE"
    assert active.active_configuration is not None
    assert active.active_configuration.configuration_bundle_id == first.configuration_bundle_id
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM configuration_bundles") == (1,)
