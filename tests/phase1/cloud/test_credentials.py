from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3  # type: ignore[import-untyped]
import pytest
import sqlalchemy as sa
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import ClientError  # type: ignore[import-untyped]

from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationDeniedError
from warehouse_vpc.cloud.credentials import (
    AwsSecretsManagerCredentialStore,
    CameraCredentialService,
    CredentialError,
    CredentialSecretStoreError,
    RtspCredentialSubmission,
    StoredCredentialSecret,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import camera_credentials, metadata
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OTHER_ORG = "org_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
OTHER_FAC = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
CAM = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ADMIN = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OUTSIDER = "usr_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
NOW = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
CANARY = "rtsp://canary-user:phase1-canary-secret@camera.example.test/live"


class _SecretStore:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.version = 0
        self.deleted: list[str] = []
        self.restored: list[tuple[str, str, str]] = []
        self.cleanup_fails = False

    def create(self, *, secret_name: str, value: bytes) -> StoredCredentialSecret:
        self.version += 1
        reference = f"arn:aws:secretsmanager:us-east-1:123456789012:secret:{secret_name}"
        self.values[reference] = value
        return StoredCredentialSecret(reference, f"v{self.version}")

    def replace(self, *, secret_reference: str, value: bytes) -> StoredCredentialSecret:
        self.version += 1
        self.values[secret_reference] = value
        return StoredCredentialSecret(secret_reference, f"v{self.version}")

    def delete(self, *, secret_reference: str) -> None:
        self.deleted.append(secret_reference)
        if self.cleanup_fails:
            raise CredentialError("simulated cleanup failure")
        self.values.pop(secret_reference, None)

    def restore(
        self, *, secret_reference: str, current_version: str, previous_version: str
    ) -> None:
        self.restored.append((secret_reference, current_version, previous_version))
        if self.cleanup_fails:
            raise CredentialError("simulated cleanup failure")

    def read(self, *, secret_reference: str, version_reference: str) -> bytes:
        del version_reference
        try:
            return self.values[secret_reference]
        except KeyError as exc:
            raise CredentialError("simulated missing secret") from exc


def _scope() -> FacilityScope:
    return FacilityScope(organization_id=ORG, facility_id=FAC)


def _session(user_id: str = ADMIN) -> AuthenticatedHumanSession:
    return AuthenticatedHumanSession(
        user_id=user_id,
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
                sa.insert(metadata.tables["organizations"]),
                [
                    {"organization_id": ORG, "display_name": "Tenant"},
                    {"organization_id": OTHER_ORG, "display_name": "Other"},
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["users"]),
                [
                    {
                        "user_id": ADMIN,
                        "identity_provider_issuer": "https://id.test",
                        "identity_provider_subject": "admin",
                    },
                    {
                        "user_id": OUTSIDER,
                        "identity_provider_issuer": "https://id.test",
                        "identity_provider_subject": "outsider",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["facilities"]),
                [
                    {
                        "organization_id": ORG,
                        "facility_id": FAC,
                        "display_name": "Facility",
                        "time_zone": "America/Toronto",
                    },
                    {
                        "organization_id": OTHER_ORG,
                        "facility_id": OTHER_FAC,
                        "display_name": "Other",
                        "time_zone": "America/Toronto",
                    },
                ],
            )
            connection.execute(
                sa.insert(metadata.tables["organization_memberships"]).values(
                    organization_id=ORG, user_id=ADMIN
                )
            )
            connection.execute(
                sa.insert(metadata.tables["organization_role_assignments"]).values(
                    organization_id=ORG, user_id=ADMIN
                )
            )
            connection.execute(
                sa.insert(metadata.tables["cameras"]).values(
                    camera_id=CAM,
                    organization_id=ORG,
                    facility_id=FAC,
                    display_name="Camera",
                    time_zone="America/Toronto",
                )
            )
        yield CloudRepositoryStore(database)
    finally:
        engine.dispose()


def test_create_replace_is_authorized_masked_and_never_persists_plaintext(
    store: CloudRepositoryStore,
) -> None:
    secrets = _SecretStore()
    service = CameraCredentialService(store, secrets)
    created = service.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(CANARY, "canary-user"),
    )
    replaced = service.replace(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(
            "rtsp://replacement:another-canary@camera.example.test/live", "replacement"
        ),
    )

    assert created.credential_id == replaced.credential_id
    assert created.credential_version == 1
    assert replaced.credential_version == 2
    assert service.get_metadata(session=_session(), scope=_scope(), camera_id=CAM) == replaced
    with store.transaction(_scope()) as transaction:
        row = transaction._execute(sa.select(camera_credentials)).mappings().one()
        assert CANARY not in str(dict(row))
        assert row["secret_reference"].startswith("arn:")
    assert CANARY.encode() not in repr(created).encode()
    assert CANARY.encode() not in repr(replaced).encode()


def test_wrong_authority_and_invalid_input_cannot_write_a_secret(
    store: CloudRepositoryStore,
) -> None:
    secrets = _SecretStore()
    service = CameraCredentialService(store, secrets)
    with pytest.raises(AuthorizationDeniedError):
        service.create(
            session=_session(OUTSIDER),
            scope=_scope(),
            camera_id=CAM,
            submission=RtspCredentialSubmission(CANARY, "canary-user"),
        )
    with pytest.raises(AuthorizationDeniedError):
        service.get_metadata(session=_session(OUTSIDER), scope=_scope(), camera_id=CAM)
    with pytest.raises(CredentialError):
        RtspCredentialSubmission("https://camera.example.test", "camera")
    assert secrets.values == {}


@pytest.mark.parametrize(
    "rtsp_uri",
    [
        "rtsps://camera:secret@camera.example.test/live",
        "rtsp://camera.example.test/live",
        "rtsp://camera:@camera.example.test/live",
        "rtsp://:secret@camera.example.test/live",
        "rtsp://camera:secret@localhost/live",
        "rtsp://camera:secret@127.0.0.1/live",
        "rtsp://camera:secret@8.8.8.8/live",
        "rtsp://camera:secret@camera.example.test:0/live",
        "rtsp://camera:secret@camera.example.test:9999/live",
        "rtsp://camera:secret@camera.example.test/live?token=secret",
        "rtsp://camera:secret@camera.example.test/live#fragment",
    ],
)
def test_rejects_sources_the_edge_will_not_admit(rtsp_uri: str) -> None:
    with pytest.raises(CredentialError, match="credential submission is invalid"):
        RtspCredentialSubmission(rtsp_uri, "camera")


def test_rejects_a_username_hint_that_does_not_match_the_protected_uri() -> None:
    with pytest.raises(CredentialError, match="credential submission is invalid"):
        RtspCredentialSubmission(
            "rtsp://camera%20user:secret@192.168.250.250:8554/live",
            "different user",
        )


def test_revocation_fails_closed_then_allows_one_new_active_credential(
    store: CloudRepositoryStore,
) -> None:
    secrets = _SecretStore()
    service = CameraCredentialService(store, secrets)
    first = service.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(CANARY, "canary-user"),
    )

    service.revoke(session=_session(), scope=_scope(), camera_id=CAM)
    service.revoke(session=_session(), scope=_scope(), camera_id=CAM)

    with store.transaction(_scope()) as transaction:
        revoked = transaction._execute(
            sa.select(camera_credentials.c.status).where(
                camera_credentials.c.credential_id == first.credential_id
            )
        ).scalar_one()
    assert revoked == "REVOKED"
    assert secrets.deleted == [
        "arn:aws:secretsmanager:us-east-1:123456789012:secret:warehouse-vpc/credentials/v1/"
        + first.credential_id,
        "arn:aws:secretsmanager:us-east-1:123456789012:secret:warehouse-vpc/credentials/v1/"
        + first.credential_id,
    ]
    second = service.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(
            "rtsp://replacement:another-canary@camera.example.test/live", "replacement"
        ),
    )
    assert second.credential_id != first.credential_id
    assert service.get_metadata(session=_session(), scope=_scope(), camera_id=CAM) == second


def test_revocation_remains_fail_closed_when_provider_cleanup_needs_retry(
    store: CloudRepositoryStore,
) -> None:
    secrets = _SecretStore()
    service = CameraCredentialService(store, secrets)
    created = service.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(CANARY, "canary-user"),
    )
    secrets.cleanup_fails = True

    with pytest.raises(CredentialError, match="cleanup"):
        service.revoke(session=_session(), scope=_scope(), camera_id=CAM)

    with store.transaction(_scope()) as transaction:
        assert transaction._execute(
            sa.select(camera_credentials.c.status).where(
                camera_credentials.c.credential_id == created.credential_id
            )
        ).scalar_one() == "REVOKED"
    secrets.cleanup_fails = False
    service.revoke(session=_session(), scope=_scope(), camera_id=CAM)


def test_failed_transaction_with_failed_compensation_is_visible_and_secret_safe(
    store: CloudRepositoryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secrets = _SecretStore()
    secrets.cleanup_fails = True
    service = CameraCredentialService(store, secrets)

    def fail_after_secret_write(*, scope: FacilityScope, mutation: Any, **_: Any) -> Any:
        with store.transaction(scope) as transaction:
            mutation(transaction)
            raise RuntimeError("simulated database failure")

    monkeypatch.setattr(service._executor, "execute", fail_after_secret_write)

    with pytest.raises(CredentialError, match="compensation is unavailable") as exc_info:
        service.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAM,
            submission=RtspCredentialSubmission(CANARY, "canary-user"),
        )

    assert CANARY not in str(exc_info.value)
    with store.transaction(_scope()) as transaction:
        assert transaction._execute(sa.select(camera_credentials)).mappings().all() == []


def test_failed_transaction_compensates_created_and_replaced_secret_versions(
    store: CloudRepositoryStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secrets = _SecretStore()
    failing_service = CameraCredentialService(store, secrets)

    def fail_after_secret_write(*, scope: FacilityScope, mutation: Any, **_: Any) -> Any:
        with store.transaction(scope) as transaction:
            mutation(transaction)
            raise RuntimeError("simulated database failure")

    monkeypatch.setattr(failing_service._executor, "execute", fail_after_secret_write)
    with pytest.raises(RuntimeError, match="database failure"):
        failing_service.create(
            session=_session(),
            scope=_scope(),
            camera_id=CAM,
            submission=RtspCredentialSubmission(CANARY, "canary-user"),
        )
    assert len(secrets.deleted) == 1
    assert secrets.values == {}

    healthy_service = CameraCredentialService(store, secrets)
    created = healthy_service.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAM,
        submission=RtspCredentialSubmission(CANARY, "canary-user"),
    )
    healthy_secret_reference = next(iter(secrets.values))
    with pytest.raises(RuntimeError, match="database failure"):
        failing_service.replace(
            session=_session(),
            scope=_scope(),
            camera_id=CAM,
            submission=RtspCredentialSubmission(
                "rtsp://other:replacement@camera.example.test/live", "other"
            ),
        )

    assert secrets.restored == [(healthy_secret_reference, "v3", "v2")]
    assert (
        healthy_service.get_metadata(session=_session(), scope=_scope(), camera_id=CAM) == created
    )


def test_aws_secret_manager_adapter_keeps_the_canary_only_in_the_secret_store(
    phase1_aws_environment: Any,
) -> None:
    environment = phase1_aws_environment
    client = boto3.client(
        "secretsmanager",
        region_name=environment.region,
        endpoint_url=environment.endpoint_url,
        aws_access_key_id=environment.access_key_id,
        aws_secret_access_key=environment.secret_access_key,
        config=Config(retries={"max_attempts": 1}),
    )
    adapter = AwsSecretsManagerCredentialStore(client)
    secret = adapter.create(
        secret_name=f"warehouse-vpc/credentials/test/{new_identity(IdentityKind.CREDENTIAL)}",
        value=CANARY.encode(),
    )
    stored = client.get_secret_value(SecretId=secret.secret_reference)
    assert stored["SecretBinary"] == CANARY.encode()
    assert (
        adapter.read(
            secret_reference=secret.secret_reference,
            version_reference=secret.version_reference,
        )
        == CANARY.encode()
    )
    replacement = adapter.replace(secret_reference=secret.secret_reference, value=b"replacement")
    assert (
        adapter.read(
            secret_reference=secret.secret_reference,
            version_reference=replacement.version_reference,
        )
        == b"replacement"
    )
    assert replacement.secret_reference == secret.secret_reference
    adapter.delete(secret_reference=secret.secret_reference)


def test_aws_secret_manager_provider_failure_is_distinct_from_invalid_input() -> None:
    class DeniedSecretsManager:
        def create_secret(self, **_: object) -> object:
            raise ClientError(
                {"Error": {"Code": "AccessDeniedException", "Message": "private detail"}},
                "CreateSecret",
            )

    adapter = AwsSecretsManagerCredentialStore(DeniedSecretsManager())

    with pytest.raises(CredentialSecretStoreError, match="storage is unavailable") as exc_info:
        adapter.create(
            secret_name="warehouse-vpc/credentials/v1/cred_" + "a" * 32,
            value=b"SYNTHETIC_SECRET_VALUE",
        )

    assert "private detail" not in str(exc_info.value)
