from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from warehouse_vpc.cloud.agent_auth import (
    AgentRequestAuthenticationError,
    AgentRequestAuthenticator,
    AgentRequestPolicy,
)
from warehouse_vpc.cloud.agent_ingress import AwsIotRuleAgentIngress, agent_request_rule_sql
from warehouse_vpc.cloud.database import CloudDatabaseConfig, create_cloud_engine
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    agent_request_denials,
    agent_request_receipts,
    agent_trust_operations,
    metadata,
    pairing_challenges,
)
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.credentials import CredentialDeliveryRequest
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest, ReplayDisposition

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_A = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC_B = "fac_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
AGENT_A = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT_B = "agent_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
INST_A = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INST_B = "inst_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ADMIN = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
PRINCIPAL_A = "a" * 64
PRINCIPAL_B = "b" * 64
NOW = datetime(2026, 8, 17, 16, 0, tzinfo=UTC)


def _scope(
    *,
    facility_id: str = FAC_A,
    site_agent_id: str = AGENT_A,
    installation_id: str = INST_A,
) -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=facility_id,
        site_agent_id=site_agent_id,
        agent_installation_id=installation_id,
    )


def _request(
    *,
    scope: AgentInstallationScope | None = None,
    message_id: str | None = None,
    operation_id: str | None = None,
    produced_at: datetime = NOW,
    request_kind: str = "capability_advertisement",
) -> ContractEnvelope[AuthenticatedAgentRequest]:
    return ContractEnvelope[AuthenticatedAgentRequest].create(
        contract_name="trust.agent_request",
        schema_version=1,
        message_id=message_id,
        operation=OperationReference(
            kind="agent_request", identity=operation_id or new_identity(IdentityKind.OPERATION)
        ),
        scope=scope or _scope(),
        produced_at=produced_at,
        payload=AuthenticatedAgentRequest(
            request_kind=request_kind,
            correlation_id=new_identity(IdentityKind.CORRELATION),
            advertisement=AgentCapabilityAdvertisement(
                agent_software_version="1.0.0",
                supported_contracts=(
                    AdvertisedContractSupport(
                        contract_name="trust.agent_request", schema_versions=(1,)
                    ),
                ),
                capabilities=("trust.replay.v1",),
            ),
        ),
    )


def _seed(database_url: str) -> CloudRepositoryStore:
    config = CloudDatabaseConfig(database_url=database_url)
    upgrade_database(config)
    engine = create_cloud_engine(config)
    try:
        with engine.begin() as connection:
            connection.execute(sa.insert(metadata.tables["organizations"]).values(organization_id=ORG, display_name="Tenant"))
            connection.execute(sa.insert(metadata.tables["users"]).values(user_id=ADMIN, identity_provider_issuer="https://id.example.test", identity_provider_subject="admin"))
            connection.execute(sa.insert(metadata.tables["facilities"]), [
                {"organization_id": ORG, "facility_id": FAC_A, "display_name": "A", "time_zone": "America/Toronto"},
                {"organization_id": ORG, "facility_id": FAC_B, "display_name": "B", "time_zone": "America/Toronto"},
            ])
            connection.execute(sa.insert(metadata.tables["site_agents"]), [
                {"organization_id": ORG, "facility_id": FAC_A, "site_agent_id": AGENT_A, "display_name": "A"},
                {"organization_id": ORG, "facility_id": FAC_B, "site_agent_id": AGENT_B, "display_name": "B"},
            ])
            connection.execute(sa.insert(agent_installations), [
                {"agent_installation_id": INST_A, "organization_id": ORG, "facility_id": FAC_A, "site_agent_id": AGENT_A, "pairing_state": "PAIRED"},
                {"agent_installation_id": INST_B, "organization_id": ORG, "facility_id": FAC_B, "site_agent_id": AGENT_B, "pairing_state": "REVOKED"},
            ])
            connection.execute(sa.insert(pairing_challenges), [
                {"challenge_digest": "1" * 64, "organization_id": ORG, "facility_id": FAC_A, "site_agent_id": AGENT_A, "created_by_user_id": ADMIN, "status": "CONFIRMED", "expires_at": NOW + timedelta(minutes=15), "agent_installation_id": INST_A, "certificate_signing_request": "csr", "confirmation_expires_at": NOW + timedelta(minutes=15), "device_certificate": "certificate", "control_endpoint": "edge.iot.example.test", "certificate_principal": PRINCIPAL_A, "certificate_arn": "arn:aws:iot:us-east-1:123456789012:cert/" + PRINCIPAL_A, "transport_state": "ISSUED", "created_at": NOW - timedelta(minutes=1), "updated_at": NOW - timedelta(minutes=1)},
                {"challenge_digest": "2" * 64, "organization_id": ORG, "facility_id": FAC_B, "site_agent_id": AGENT_B, "created_by_user_id": ADMIN, "status": "CONFIRMED", "expires_at": NOW + timedelta(minutes=15), "agent_installation_id": INST_B, "certificate_signing_request": "csr", "confirmation_expires_at": NOW + timedelta(minutes=15), "device_certificate": "certificate", "control_endpoint": "edge.iot.example.test", "certificate_principal": PRINCIPAL_B, "certificate_arn": "arn:aws:iot:us-east-1:123456789012:cert/" + PRINCIPAL_B, "transport_state": "ISSUED", "created_at": NOW - timedelta(minutes=1), "updated_at": NOW - timedelta(minutes=1)},
            ])
            connection.execute(sa.insert(agent_device_certificates), [
                {"certificate_principal": PRINCIPAL_A, "certificate_arn": "arn:aws:iot:us-east-1:123456789012:cert/" + PRINCIPAL_A, "agent_installation_id": INST_A, "status": "ACTIVE"},
                {"certificate_principal": PRINCIPAL_B, "certificate_arn": "arn:aws:iot:us-east-1:123456789012:cert/" + PRINCIPAL_B, "agent_installation_id": INST_B, "status": "ACTIVE"},
            ])
    finally:
        engine.dispose()
    return CloudRepositoryStore(config)


def _authenticator(store: CloudRepositoryStore) -> AgentRequestAuthenticator:
    return AgentRequestAuthenticator(
        store,
        policy=AgentRequestPolicy(
            maximum_age=timedelta(minutes=2), maximum_future_skew=timedelta(seconds=10)
        ),
        now=lambda: NOW,
    )


def _denial_codes(database_url: str) -> list[str]:
    engine = create_cloud_engine(CloudDatabaseConfig(database_url=database_url))
    try:
        with engine.connect() as connection:
            return list(connection.execute(sa.select(agent_request_denials.c.error_code)).scalars())
    finally:
        engine.dispose()


def test_authenticated_request_derives_scope_and_accepts_only_once(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        auth = _authenticator(store)
        request = _request()
        first = auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=request)
        duplicate = auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=request)
        assert first.scope == _scope()
        assert first.replay_disposition is ReplayDisposition.FIRST_SEEN
        assert first.should_execute is True
        assert duplicate.replay_disposition is ReplayDisposition.EXACT_MESSAGE_DUPLICATE
        assert duplicate.should_execute is False


def test_authenticated_request_rejects_a_broker_topic_outside_its_installation(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store, pytest.raises(AgentRequestAuthenticationError) as raised:
        _authenticator(store).authenticate(
            certificate_principal=PRINCIPAL_A,
            envelope=_request(),
            mqtt_topic=f"warehouse-vpc/v1/{INST_B}/requests",
        )
    assert raised.value.error.code is ErrorCode.FORBIDDEN


def test_iot_rule_ingress_uses_broker_principal_and_exact_request_topic(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        request = _request()
        result = AwsIotRuleAgentIngress(_authenticator(store)).handle(
            {
                **request.model_dump(mode="json"),
                "certificate_principal": PRINCIPAL_A,
                "mqtt_topic": f"warehouse-vpc/v1/{INST_A}/requests",
            }
        )
    assert result.accepted is True
    assert result.should_execute is True
    assert result.error is None
    assert "principal()" in agent_request_rule_sql()
    assert "topic()" in agent_request_rule_sql()


def test_iot_rule_ingress_refuses_credential_delivery_over_mqtt(
    isolated_cloud_database_url: str,
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        request = ContractEnvelope[CredentialDeliveryRequest].create(
            contract_name="credential.delivery",
            schema_version=1,
            operation=OperationReference(
                kind="credential_delivery", identity=new_identity(IdentityKind.OPERATION)
            ),
            scope=_scope(),
            payload=CredentialDeliveryRequest(
                credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                camera_id="cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                correlation_id=new_identity(IdentityKind.CORRELATION),
                advertisement=AgentCapabilityAdvertisement(
                    agent_software_version="1.0.0",
                    supported_contracts=(
                        AdvertisedContractSupport(
                            contract_name="credential.delivery", schema_versions=(1,)
                        ),
                    ),
                ),
            ),
            produced_at=NOW,
        )
        result = AwsIotRuleAgentIngress(_authenticator(store)).handle(
            {
                **request.model_dump(mode="json"),
                "certificate_principal": PRINCIPAL_A,
                "mqtt_topic": f"warehouse-vpc/v1/{INST_A}/requests",
            }
        )
    assert result.accepted is False
    assert result.error is not None and result.error.code is ErrorCode.INVALID_REQUEST


def test_concurrent_duplicate_is_serialized_to_one_execution(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        request = _request()
        with ThreadPoolExecutor(max_workers=2) as executor:
            decisions = list(
                executor.map(
                    lambda _: _authenticator(store).authenticate(
                        certificate_principal=PRINCIPAL_A, envelope=request
                    ),
                    range(2),
                )
            )
        assert sum(decision.should_execute for decision in decisions) == 1
        assert {decision.replay_disposition for decision in decisions} == {
            ReplayDisposition.FIRST_SEEN,
            ReplayDisposition.EXACT_MESSAGE_DUPLICATE,
        }


def test_forged_revoked_and_cross_facility_requests_are_safe_and_audited(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        auth = _authenticator(store)
        for principal, request, expected in (
            ("c" * 64, _request(), ErrorCode.UNAUTHORIZED),
            (PRINCIPAL_B, _request(scope=_scope(facility_id=FAC_B, site_agent_id=AGENT_B, installation_id=INST_B)), ErrorCode.UNAUTHORIZED),
            (PRINCIPAL_A, _request(scope=_scope(facility_id=FAC_B, site_agent_id=AGENT_B, installation_id=INST_B)), ErrorCode.FORBIDDEN),
        ):
            with pytest.raises(AgentRequestAuthenticationError) as raised:
                auth.authenticate(certificate_principal=principal, envelope=request)
            assert raised.value.error.code is expected
        assert _denial_codes(isolated_cloud_database_url) == ["UNAUTHORIZED", "UNAUTHORIZED", "FORBIDDEN"]


def test_replacement_certificate_is_accepted_only_during_its_cutover_window(
    isolated_cloud_database_url: str,
) -> None:
    replacement = "d" * 64
    operation = "op_" + "d" * 32
    with _seed(isolated_cloud_database_url) as store:
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.begin() as connection:
                arn = "arn:aws:iot:us-east-1:123456789012:cert/" + replacement
                connection.execute(
                    sa.insert(agent_device_certificates).values(
                        certificate_principal=replacement,
                        certificate_arn=arn,
                        agent_installation_id=INST_A,
                        status="CUTOVER",
                    )
                )
                connection.execute(
                    sa.insert(agent_trust_operations).values(
                        operation_id=operation,
                        agent_installation_id=INST_A,
                        operation_kind="ROTATION",
                        status="CUTOVER",
                        certificate_signing_request="csr",
                        old_certificate_principal=PRINCIPAL_A,
                        new_certificate_principal=replacement,
                        new_certificate_arn=arn,
                        new_device_certificate="certificate",
                        expires_at=NOW + timedelta(minutes=15),
                    )
                )
        finally:
            engine.dispose()
        assert _authenticator(store).authenticate(
            certificate_principal=replacement, envelope=_request()
        ).should_execute
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.begin() as connection:
                connection.execute(
                    sa.update(agent_trust_operations)
                    .where(agent_trust_operations.c.operation_id == operation)
                    .values(expires_at=NOW - timedelta(seconds=1))
                )
        finally:
            engine.dispose()
        with pytest.raises(AgentRequestAuthenticationError) as raised:
            _authenticator(store).authenticate(
                certificate_principal=replacement, envelope=_request()
            )
        assert raised.value.error.code is ErrorCode.UNAUTHORIZED


def test_changed_message_or_operation_bytes_are_denied_and_audited(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        auth = _authenticator(store)
        accepted = _request()
        auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=accepted)
        conflicting = _request(
            message_id=accepted.message_id,
            operation_id=accepted.operation.identity,
            request_kind="different_request",
        )
        with pytest.raises(AgentRequestAuthenticationError) as raised:
            auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=conflicting)
        assert raised.value.error.code is ErrorCode.REPLAY_DETECTED
        assert _denial_codes(isolated_cloud_database_url) == ["REPLAY_DETECTED"]


def test_legitimate_operation_retry_does_not_reexecute(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        auth = _authenticator(store)
        first = _request()
        retry = ContractEnvelope[AuthenticatedAgentRequest].create(
            contract_name=first.contract_name,
            schema_version=first.schema_version,
            operation=first.operation,
            scope=first.scope,
            payload=first.payload,
            produced_at=first.produced_at,
        )
        auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=first)
        decision = auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=retry)
        assert decision.replay_disposition is ReplayDisposition.LEGITIMATE_OPERATION_RETRY
        assert decision.should_execute is False
        engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
        try:
            with engine.connect() as connection:
                assert connection.execute(sa.select(sa.func.count()).select_from(agent_request_receipts)).scalar_one() == 1
        finally:
            engine.dispose()


@pytest.mark.parametrize(
    ("produced_at", "code"),
    [(NOW - timedelta(minutes=3), ErrorCode.REQUEST_EXPIRED), (NOW + timedelta(seconds=11), ErrorCode.INVALID_REQUEST)],
)
def test_expired_and_future_requests_are_denied_and_audited(
    isolated_cloud_database_url: str, produced_at: datetime, code: ErrorCode
) -> None:
    with _seed(isolated_cloud_database_url) as store:
        with pytest.raises(AgentRequestAuthenticationError) as raised:
            _authenticator(store).authenticate(
                certificate_principal=PRINCIPAL_A, envelope=_request(produced_at=produced_at)
            )
        assert raised.value.error.code is code
        assert _denial_codes(isolated_cloud_database_url) == [code.value]


def test_agent_security_records_are_append_only(isolated_cloud_database_url: str) -> None:
    with _seed(isolated_cloud_database_url) as store:
        auth = _authenticator(store)
        auth.authenticate(certificate_principal=PRINCIPAL_A, envelope=_request())
        with pytest.raises(AgentRequestAuthenticationError):
            auth.authenticate(certificate_principal="c" * 64, envelope=_request())

    engine = create_cloud_engine(CloudDatabaseConfig(database_url=isolated_cloud_database_url))
    try:
        with engine.connect() as connection:
            for statement in (
                sa.update(agent_request_receipts).values(operation_kind="changed"),
                sa.delete(agent_request_receipts),
                sa.update(agent_request_denials).values(error_code="FORBIDDEN"),
                sa.delete(agent_request_denials),
            ):
                with pytest.raises(sa.exc.DBAPIError, match="append-only"), connection.begin():
                    connection.execute(statement)
    finally:
        engine.dispose()
