from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from warehouse_vpc.cloud.agent_auth import (
    AgentRequestAuthenticationError,
    AgentRequestAuthenticator,
    AgentRequestPolicy,
)
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementError,
    ConfigurationAcknowledgementService,
    ConfigurationPollingService,
)
from warehouse_vpc.cloud.credential_delivery import (
    CredentialDeliveryAuthenticationError,
    CredentialDeliveryError,
    CredentialDeliveryService,
)
from warehouse_vpc.cloud.credentials import (
    CameraCredentialService,
    RtspCredentialSubmission,
    StoredCredentialSecret,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    camera_credentials,
    cameras,
    configuration_bundles,
    configuration_current_selections,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.configuration import (
    ActiveConfiguration,
    ConfigurationAcknowledgement,
    ConfigurationBundle,
    ConfigurationCompatibility,
    ConfigurationDelivery,
    ConfigurationDraft,
    ConfigurationNoChange,
    ConfigurationPollRequest,
    ConfigurationUpgradeRequired,
)
from warehouse_vpc.contracts.credentials import (
    CredentialDeliveryRequest,
    CredentialLifecycleRequest,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ADMIN = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
PRINCIPAL = "a" * 64
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CREDENTIAL = "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
NOW = datetime(2026, 8, 18, 19, 0, tzinfo=UTC)


def _scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=INSTALLATION,
    )


def _advertisement(*, supported: bool = True, capable: bool = True) -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="configuration.acknowledgement", schema_versions=(1,)
            ),
            AdvertisedContractSupport(
                contract_name="configuration.acknowledgement_result", schema_versions=(1,)
            ),
            AdvertisedContractSupport(
                contract_name="configuration.bundle", schema_versions=(1,) if supported else (2,)
            ),
            AdvertisedContractSupport(contract_name="configuration.poll", schema_versions=(1,)),
            AdvertisedContractSupport(
                contract_name="configuration.poll_result", schema_versions=(1,)
            ),
        ),
        capabilities=("configuration.non-live",) if capable else (),
    )


def _request(
    *,
    advertisement: AgentCapabilityAdvertisement,
    active: ActiveConfiguration | None = None,
) -> ContractEnvelope[ConfigurationPollRequest]:
    return ContractEnvelope[ConfigurationPollRequest].create(
        contract_name="configuration.poll",
        schema_version=1,
        operation=OperationReference(
            kind="configuration_poll", identity=new_identity(IdentityKind.OPERATION)
        ),
        scope=_scope(),
        payload=ConfigurationPollRequest(
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=advertisement,
            active_configuration=active,
        ),
        produced_at=NOW,
    )


def _bundle() -> ConfigurationBundle:
    draft = ConfigurationDraft(
        scope=_scope(),
        compatibility=ConfigurationCompatibility(
            minimum_schema_version=1,
            maximum_schema_version=1,
            required_capabilities=("configuration.non-live",),
        ),
    )
    return ConfigurationBundle(
        configuration_bundle_id="cfg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_version=1,
        content_digest=draft.content_digest,
        draft=draft,
    )


def _second_bundle() -> ConfigurationBundle:
    draft = ConfigurationDraft(
        scope=_scope(),
        compatibility=ConfigurationCompatibility(
            minimum_schema_version=1,
            maximum_schema_version=1,
            required_capabilities=("configuration.non-live", "configuration.rollback"),
        ),
    )
    return ConfigurationBundle(
        configuration_bundle_id="cfg_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        configuration_version=2,
        content_digest=draft.content_digest,
        draft=draft,
    )


def _session() -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=ADMIN,
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=14),
        authenticated_at=NOW - timedelta(hours=1),
    )


@pytest.fixture()
def store(isolated_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    database = CloudDatabaseConfig(database_url=isolated_cloud_database_url)
    upgrade_database(database)
    engine = create_cloud_engine(database)
    try:
        with engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["organizations"]).values(
                    organization_id=ORG, display_name="Tenant"
                )
            )
            connection.execute(
                sa.insert(metadata.tables["users"]).values(
                    user_id=ADMIN,
                    identity_provider_issuer="https://identity.example.test",
                    identity_provider_subject="admin",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG,
                    user_id=ADMIN,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]).values(
                    organization_id=ORG,
                    user_id=ADMIN,
                )
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Facility",
                    time_zone="America/Toronto",
                )
            )
            connection.execute(
                sa.insert(metadata.tables["site_agents"]).values(
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    display_name="Agent",
                )
            )
            connection.execute(
                sa.insert(agent_installations).values(
                    agent_installation_id=INSTALLATION,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    pairing_state="PAIRED",
                )
            )
            certificate_arn = f"arn:aws:iot:us-east-1:123456789012:cert/{PRINCIPAL}"
            connection.execute(
                sa.insert(pairing_challenges).values(
                    challenge_digest="1" * 64,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    created_by_user_id=ADMIN,
                    status="CONFIRMED",
                    expires_at=NOW + timedelta(minutes=15),
                    agent_installation_id=INSTALLATION,
                    certificate_signing_request="csr",
                    confirmation_expires_at=NOW + timedelta(minutes=15),
                    device_certificate="certificate",
                    control_endpoint="edge.iot.example.test",
                    certificate_principal=PRINCIPAL,
                    certificate_arn=certificate_arn,
                    transport_state="ISSUED",
                    created_at=NOW - timedelta(minutes=1),
                    updated_at=NOW - timedelta(minutes=1),
                )
            )
            connection.execute(
                sa.insert(agent_device_certificates).values(
                    certificate_principal=PRINCIPAL,
                    certificate_arn=certificate_arn,
                    agent_installation_id=INSTALLATION,
                    status="ACTIVE",
                )
            )
            bundle = _bundle()
            document = bundle.as_json()
            connection.execute(
                sa.insert(configuration_bundles).values(
                    configuration_bundle_id=bundle.configuration_bundle_id,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    agent_installation_id=INSTALLATION,
                    configuration_version=bundle.configuration_version,
                    state="PUBLISHED",
                    content_digest=bundle.content_digest,
                    bundle_digest=canonical_sha256(document),
                    bundle_document=document,
                    published_by_user_id=ADMIN,
                    published_at=NOW,
                    created_at=NOW,
                )
            )
            connection.execute(
                sa.insert(configuration_current_selections).values(
                    agent_installation_id=INSTALLATION,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    selected_configuration_bundle_id=bundle.configuration_bundle_id,
                    previous_configuration_bundle_id=None,
                    selected_at=NOW,
                    selection_reason="MIGRATED",
                )
            )
        yield CloudRepositoryStore(database)
    finally:
        engine.dispose()


def _service(store: CloudRepositoryStore) -> ConfigurationPollingService:
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )
    return ConfigurationPollingService(store, authenticator, now=lambda: NOW)


def _acknowledgement_service(store: CloudRepositoryStore) -> ConfigurationAcknowledgementService:
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )
    return ConfigurationAcknowledgementService(store, authenticator, now=lambda: NOW)


def _acknowledgement_request(
    *,
    outbox_item_id: str = "outbox_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    message_id: str | None = None,
) -> ContractEnvelope[ConfigurationAcknowledgement]:
    bundle = _bundle()
    return ContractEnvelope[ConfigurationAcknowledgement].create(
        contract_name="configuration.acknowledgement",
        schema_version=1,
        message_id=message_id,
        operation=OperationReference(kind="configuration_acknowledgement", identity=outbox_item_id),
        scope=_scope(),
        payload=ConfigurationAcknowledgement(
            correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            advertisement=_advertisement(),
            outbox_item_id=outbox_item_id,
            configuration_bundle_id=bundle.configuration_bundle_id,
            content_digest=bundle.content_digest,
            result="APPLIED",
            applied_at=NOW,
            active_configuration=ActiveConfiguration(
                configuration_bundle_id=bundle.configuration_bundle_id,
                content_digest=bundle.content_digest,
            ),
        ),
        produced_at=NOW,
    )


class _CredentialSecrets:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], bytes] = {}

    def create(self, *, secret_name: str, value: bytes) -> StoredCredentialSecret:
        raise AssertionError(f"unexpected credential creation for {secret_name}")

    def replace(self, *, secret_reference: str, value: bytes) -> StoredCredentialSecret:
        version_reference = "v2"
        self.values[(secret_reference, version_reference)] = value
        return StoredCredentialSecret(
            secret_reference=secret_reference,
            version_reference=version_reference,
        )

    def delete(self, *, secret_reference: str) -> None:
        self.values = {
            key: value for key, value in self.values.items() if key[0] != secret_reference
        }

    def restore(
        self, *, secret_reference: str, current_version: str, previous_version: str
    ) -> None:
        raise AssertionError(
            "unexpected credential replacement compensation "
            f"for {secret_reference} from {current_version} to {previous_version}"
        )

    def read(self, *, secret_reference: str, version_reference: str) -> bytes:
        return self.values[(secret_reference, version_reference)]


def _credential_request(
    *, operation_id: str, message_id: str | None = None,
) -> ContractEnvelope[CredentialDeliveryRequest]:
    return ContractEnvelope[CredentialDeliveryRequest].create(
        contract_name="credential.delivery",
        schema_version=1,
        message_id=message_id,
        operation=OperationReference(kind="credential_delivery", identity=operation_id),
        scope=_scope(),
        payload=CredentialDeliveryRequest(
            credential_id=CREDENTIAL,
            camera_id=CAMERA,
            correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            advertisement=_advertisement(),
        ),
        produced_at=NOW,
    )


def _credential_lifecycle_request(*, operation_id: str) -> ContractEnvelope[CredentialLifecycleRequest]:
    return ContractEnvelope[CredentialLifecycleRequest].create(
        contract_name="credential.lifecycle",
        schema_version=1,
        operation=OperationReference(kind="credential_lifecycle", identity=operation_id),
        scope=_scope(),
        payload=CredentialLifecycleRequest(
            credential_id=CREDENTIAL,
            camera_id=CAMERA,
            correlation_id="corr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            advertisement=_advertisement(),
        ),
        produced_at=NOW,
    )


def _certificate() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "edge-test")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "edge-test")]))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - timedelta(minutes=1))
        .not_valid_after(NOW + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def test_poll_selects_the_newest_compatible_bundle_then_converges_to_no_change(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    first = service.poll(certificate_principal=PRINCIPAL, request=_request(advertisement=_advertisement()))
    assert isinstance(first.payload.result, ConfigurationDelivery)
    delivered = first.payload.result.bundle
    assert delivered == _bundle()

    second = service.poll(
        certificate_principal=PRINCIPAL,
        request=_request(
            advertisement=_advertisement(),
            active=ActiveConfiguration(
                configuration_bundle_id=delivered.configuration_bundle_id,
                content_digest=delivered.content_digest,
            ),
        ),
    )
    assert isinstance(second.payload.result, ConfigurationNoChange)


def test_poll_returns_safe_upgrade_required_and_denies_an_untrusted_principal(
    store: CloudRepositoryStore,
) -> None:
    service = _service(store)
    incompatible = service.poll(
        certificate_principal=PRINCIPAL,
        request=_request(advertisement=_advertisement(supported=False)),
    )
    assert isinstance(incompatible.payload.result, ConfigurationUpgradeRequired)
    assert incompatible.payload.result.compatibility.error.code is ErrorCode.UNSUPPORTED_SCHEMA
    assert incompatible.payload.result.compatibility.preserve_active_configuration is True

    missing_capability = service.poll(
        certificate_principal=PRINCIPAL,
        request=_request(advertisement=_advertisement(capable=False)),
    )
    assert isinstance(missing_capability.payload.result, ConfigurationUpgradeRequired)
    assert missing_capability.payload.result.compatibility.error.code is ErrorCode.UNSUPPORTED_CAPABILITY
    assert missing_capability.payload.result.compatibility.preserve_active_configuration is True

    with pytest.raises(AgentRequestAuthenticationError) as rejected:
        service.poll(
            certificate_principal="b" * 64,
            request=_request(advertisement=_advertisement()),
        )
    assert rejected.value.error.code is ErrorCode.UNAUTHORIZED


def test_configuration_acknowledgement_is_idempotent_and_projects_only_exact_applied_state(
    store: CloudRepositoryStore,
) -> None:
    service = _acknowledgement_service(store)
    first = _acknowledgement_request(message_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    first_result = service.acknowledge(certificate_principal=PRINCIPAL, request=first)
    retry = _acknowledgement_request(message_id="msg_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
    retry_result = service.acknowledge(certificate_principal=PRINCIPAL, request=retry)

    assert first_result.payload.outbox_item_id == first.payload.outbox_item_id
    assert retry_result.payload.outbox_item_id == first.payload.outbox_item_id
    projection = service.status(_scope())
    assert projection is not None
    assert projection.delivery_status == "DELIVERED"
    assert projection.application_status == "APPLIED"
    assert projection.selected_bundle.configuration_bundle_id == first.payload.configuration_bundle_id
    assert projection.stale_acknowledgement_count == 0


def test_stale_acknowledgements_and_rollback_only_select_prior_applied_bundle(
    store: CloudRepositoryStore,
) -> None:
    service = _acknowledgement_service(store)
    service.acknowledge(
        certificate_principal=PRINCIPAL,
        request=_acknowledgement_request(message_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"),
    )
    first = _bundle()
    second = _second_bundle()
    third_draft = ConfigurationDraft(
        scope=_scope(),
        compatibility=ConfigurationCompatibility(
            minimum_schema_version=1,
            maximum_schema_version=1,
            required_capabilities=("configuration.current", "configuration.non-live"),
        ),
    )
    third = ConfigurationBundle(
        configuration_bundle_id="cfg_cccccccccccccccccccccccccccccccc",
        configuration_version=3,
        content_digest=third_draft.content_digest,
        draft=third_draft,
    )
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        for bundle in (second, third):
            document = bundle.as_json()
            transaction._execute(
                sa.insert(configuration_bundles).values(
                    configuration_bundle_id=bundle.configuration_bundle_id,
                    organization_id=ORG,
                    facility_id=FAC,
                    site_agent_id=AGENT,
                    agent_installation_id=INSTALLATION,
                    configuration_version=bundle.configuration_version,
                    state="PUBLISHED",
                    content_digest=bundle.content_digest,
                    bundle_digest=canonical_sha256(document),
                    bundle_document=document,
                    published_by_user_id=ADMIN,
                    published_at=NOW,
                    created_at=NOW,
                )
            )
        transaction._execute(
            sa.update(configuration_current_selections)
            .where(configuration_current_selections.c.agent_installation_id == INSTALLATION)
            .values(
                selected_configuration_bundle_id=third.configuration_bundle_id,
                previous_configuration_bundle_id=second.configuration_bundle_id,
                selected_at=NOW,
                selection_reason="PUBLISH",
                updated_at=NOW,
            )
        )
    stale = service.status(_scope())
    assert stale is not None
    assert stale.selected_bundle == third
    assert stale.delivery_status == "AVAILABLE_TO_AGENT"
    assert stale.application_status is None
    assert stale.stale_acknowledgement_count == 1
    assert stale.latest_stale_acknowledgement_received_at == NOW

    with pytest.raises(ConfigurationAcknowledgementError, match="unavailable"):
        service.rollback(
            session=_session(),
            scope=FacilityScope(organization_id=ORG, facility_id=FAC),
            agent_installation_id=INSTALLATION,
            target_configuration_bundle_id=second.configuration_bundle_id,
        )
    rolled_back = service.rollback(
        session=_session(),
        scope=FacilityScope(organization_id=ORG, facility_id=FAC),
        agent_installation_id=INSTALLATION,
        target_configuration_bundle_id=first.configuration_bundle_id,
    )
    assert rolled_back == first
    current = service.status(_scope())
    assert current is not None
    assert current.selected_bundle == first
    assert current.application_status == "APPLIED"
    assert current.stale_acknowledgement_count == 0


def test_credential_delivery_pins_one_version_to_a_retried_paired_operation(
    store: CloudRepositoryStore,
) -> None:
    first_uri = "rtsp://canary:first@camera.example.test/live"
    second_uri = "rtsp://canary:second@camera.example.test/live"
    first_secret = RtspCredentialSubmission(first_uri, "canary").secret_bytes()
    second_secret = RtspCredentialSubmission(second_uri, "canary").secret_bytes()
    reference = "arn:aws:secretsmanager:us-east-1:123456789012:secret:credential"
    secrets = _CredentialSecrets()
    secrets.values[(reference, "v1")] = first_secret
    with store.transaction(FacilityScope(organization_id=ORG, facility_id=FAC)) as transaction:
        transaction._execute(
            sa.insert(cameras).values(
                camera_id=CAMERA, organization_id=ORG, facility_id=FAC,
                display_name="Camera", time_zone="America/Toronto",
            )
        )
        transaction._execute(
            sa.insert(camera_credentials).values(
                credential_id=CREDENTIAL, organization_id=ORG, facility_id=FAC,
                camera_id=CAMERA, credential_version=1, secret_reference=reference,
                secret_version_reference="v1",  # noqa: S106 - opaque provider version fixture
                username_hint="canary", rotated_at=NOW,
                rotated_by_user_id=ADMIN,
                created_at=NOW,
                updated_at=NOW,
            )
        )
    iam_event = {
        "requestContext": {
            "identity": {
                "accessKey": "ASIA" + "1234567890123456",
                "userArn": "arn:aws:sts::123456789012:assumed-role/warehouse-vpc-development-agent-credential/device-session",
            }
        },
        "pathParameters": {"certificate_principal": PRINCIPAL},
    }
    authenticator = AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )
    service = CredentialDeliveryService(
        store,
        authenticator,
        secrets,
        iam_role_arn="arn:aws:iam::123456789012:role/warehouse-vpc-development-agent-credential",
        now=lambda: NOW,
    )
    operation_id = new_identity(IdentityKind.OPERATION)
    first = service.deliver_from_api_gateway_iam(
        api_gateway_event=iam_event,
        certificate_principal=PRINCIPAL,
        request=_credential_request(operation_id=operation_id),
    )
    assert first.credential_version == 1
    assert first.secret_bytes() == first_secret
    assert first_secret not in repr(first).encode()
    rotated = CameraCredentialService(
        store, secrets, now=lambda: NOW + timedelta(days=1)
    ).replace(
        session=_session(),
        scope=FacilityScope(organization_id=ORG, facility_id=FAC),
        camera_id=CAMERA,
        submission=RtspCredentialSubmission(second_uri, "canary"),
    )
    assert rotated.credential_id == CREDENTIAL
    assert rotated.credential_version == 2
    assert secrets.read(secret_reference=reference, version_reference="v2") == second_secret
    retry = service.deliver_from_api_gateway_iam(
        api_gateway_event=iam_event,
        certificate_principal=PRINCIPAL,
        request=_credential_request(
            operation_id=operation_id, message_id=new_identity(IdentityKind.MESSAGE)
        ),
    )
    assert retry.credential_version == 1
    assert retry.secret_bytes() == first_secret
    lifecycle = service.lifecycle_from_api_gateway_iam(
        api_gateway_event=iam_event,
        certificate_principal=PRINCIPAL,
        request=_credential_lifecycle_request(operation_id=new_identity(IdentityKind.OPERATION)),
    )
    assert lifecycle.status == "ACTIVE"
    assert lifecycle.credential_version == 2
    CameraCredentialService(store, secrets, now=lambda: NOW + timedelta(days=2)).revoke(
        session=_session(),
        scope=FacilityScope(organization_id=ORG, facility_id=FAC),
        camera_id=CAMERA,
    )
    revoked = service.lifecycle_from_api_gateway_iam(
        api_gateway_event=iam_event,
        certificate_principal=PRINCIPAL,
        request=_credential_lifecycle_request(operation_id=new_identity(IdentityKind.OPERATION)),
    )
    assert revoked.status == "REVOKED"
    assert revoked.credential_version is None
    with pytest.raises(CredentialDeliveryError):
        service.deliver_from_api_gateway_iam(
            api_gateway_event=iam_event,
            certificate_principal=PRINCIPAL,
            request=_credential_request(
                operation_id=operation_id, message_id=new_identity(IdentityKind.MESSAGE)
            ),
        )
    with pytest.raises(AgentRequestAuthenticationError):
        service.deliver_from_api_gateway_iam(
            api_gateway_event={
                "requestContext": iam_event["requestContext"],
                "pathParameters": {"certificate_principal": "f" * 64},
            },
            certificate_principal="f" * 64,
            request=_credential_request(operation_id=new_identity(IdentityKind.OPERATION)),
        )
    with pytest.raises(CredentialDeliveryAuthenticationError):
        service.deliver_from_api_gateway_iam(
            api_gateway_event={
                "requestContext": iam_event["requestContext"],
                "pathParameters": {"certificate_principal": "f" * 64},
            },
            certificate_principal=PRINCIPAL,
            request=_credential_request(operation_id=new_identity(IdentityKind.OPERATION)),
        )
    with pytest.raises(CredentialDeliveryAuthenticationError):
        service.deliver_from_api_gateway_iam(
            api_gateway_event={
                "requestContext": {
                    "identity": {
                        "accessKey": "ASIA" + "1234567890123456",
                        "userArn": "arn:aws:sts::123456789012:assumed-role/unapproved/device-session",
                    }
                },
                "pathParameters": {"certificate_principal": PRINCIPAL},
            },
            certificate_principal=PRINCIPAL,
            request=_credential_request(operation_id=new_identity(IdentityKind.OPERATION)),
        )
