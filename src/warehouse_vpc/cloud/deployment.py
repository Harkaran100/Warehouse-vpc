"""Production Lambda composition for the controlled Phase 2 development stack.

Provider secrets are resolved inside the Lambda runtime and are never placed in
CloudFormation, logs, responses, or module representations. Ordinary imports do
not contact AWS; each execution environment composes its dependencies lazily.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Any, NoReturn, cast

import boto3  # type: ignore[import-untyped]
from sqlalchemy.engine import URL

from warehouse_vpc.cloud.administration import AdministrationService
from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator, AgentRequestPolicy
from warehouse_vpc.cloud.agent_dispatch import AgentFeatureDispatcher
from warehouse_vpc.cloud.api import create_lambda_handler
from warehouse_vpc.cloud.auth import (
    CognitoAccessTokenVerifier,
    CognitoAuthConfig,
    CognitoHumanSessionAuthenticator,
    InternalUserDirectory,
    SessionAuthenticationError,
    create_cognito_status_client,
)
from warehouse_vpc.cloud.camera_operations import CameraOperationProjectionService
from warehouse_vpc.cloud.configuration import (
    ConfigurationAcknowledgementService,
    ConfigurationPollingService,
    ConfigurationPublicationService,
)
from warehouse_vpc.cloud.credential_delivery import CredentialDeliveryService
from warehouse_vpc.cloud.credentials import (
    AwsSecretsManagerCredentialStore,
    CameraCredentialService,
)
from warehouse_vpc.cloud.database import CloudDatabaseConfig
from warehouse_vpc.cloud.event_ingest import EventLifecycleIngestionService
from warehouse_vpc.cloud.evidence import EvidencePlaybackService
from warehouse_vpc.cloud.evidence_delivery import EvidenceObjectDeliveryService
from warehouse_vpc.cloud.health import AgentHealthService, AwsIotDeviceShadowStore
from warehouse_vpc.cloud.health_diagnostics import PlatformHealthService
from warehouse_vpc.cloud.live_configuration_polling import LiveConfigurationPollingService
from warehouse_vpc.cloud.live_configurations import LiveShadowConfigurationService
from warehouse_vpc.cloud.live_review import LiveReviewService
from warehouse_vpc.cloud.live_status_reporting import LiveStatusReportingService
from warehouse_vpc.cloud.location_profiles import CameraLocationProfileService
from warehouse_vpc.cloud.migrations import upgrade_database
from warehouse_vpc.cloud.object_store import ObjectStoreConfig, S3EvidenceObjectStore
from warehouse_vpc.cloud.operations import OperationsAdministrationService
from warehouse_vpc.cloud.pairing import AwsIotCertificateIssuer, PairingChallengeService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.setup import FacilitySetupService
from warehouse_vpc.cloud.setup_operation_polling import SetupOperationPollingService
from warehouse_vpc.cloud.setup_operations import CameraSetupOperationService
from warehouse_vpc.cloud.setup_snapshot_delivery import SetupSnapshotDeliveryService
from warehouse_vpc.cloud.tenant_bootstrap import (
    TenantBootstrapService,
    create_cognito_tenant_bootstrap_directory,
    create_tenant_bootstrap_lambda_handler,
)
from warehouse_vpc.cloud.trust_lifecycle import AgentTrustLifecycleService
from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes

_COMPOSITION_LOCK = threading.Lock()
_IOT_DATA_ENDPOINT = re.compile(
    r"^[a-z0-9]+-ats\.iot\.us-east-1\.amazonaws\.com$"
)


def _agent_request_policy() -> AgentRequestPolicy:
    return AgentRequestPolicy(
        maximum_age=timedelta(minutes=2),
        maximum_future_skew=timedelta(seconds=10),
    )


def _required_environment(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError("deployment configuration is unavailable")
    return value


def _region() -> str:
    return _required_environment("AWS_REGION")


def _iot_data_client() -> Any:
    """Use the account-specific dual-stack data endpoint required by the no-NAT VPC."""

    endpoint = _required_environment("WAREHOUSE_VPC_IOT_DATA_ENDPOINT")
    if _IOT_DATA_ENDPOINT.fullmatch(endpoint) is None:
        raise RuntimeError("deployment IoT data endpoint is invalid")

    return boto3.client(
        "iot-data",
        region_name=_region(),
        endpoint_url=f"https://{endpoint}",
    )


@lru_cache(maxsize=1)
def _database_config() -> CloudDatabaseConfig:
    secret_arn = _required_environment("WAREHOUSE_VPC_DATABASE_SECRET_ARN")
    try:
        response = boto3.client("secretsmanager", region_name=_region()).get_secret_value(
            SecretId=secret_arn
        )
        payload = json.loads(response["SecretString"])
        username = payload["username"]
        password = payload["password"]
    except Exception as error:
        raise RuntimeError("deployment database credentials are unavailable") from error
    if (
        not isinstance(username, str)
        or not username
        or not isinstance(password, str)
        or not password
    ):
        raise RuntimeError("deployment database credentials are unavailable")
    try:
        port = int(_required_environment("WAREHOUSE_VPC_DATABASE_PORT"))
    except ValueError as error:
        raise RuntimeError("deployment database configuration is unavailable") from error
    url = URL.create(
        "postgresql+psycopg",
        username=username,
        password=password,
        host=_required_environment("WAREHOUSE_VPC_DATABASE_HOST"),
        port=port,
        database=_required_environment("WAREHOUSE_VPC_DATABASE_NAME"),
        query={"sslmode": "require"},
    )
    return CloudDatabaseConfig(database_url=url.render_as_string(hide_password=False))


def _cognito_config() -> CognitoAuthConfig:
    return CognitoAuthConfig(
        region=_region(),
        user_pool_id=_required_environment("WAREHOUSE_VPC_USER_POOL_ID"),
        client_id=_required_environment("WAREHOUSE_VPC_USER_POOL_CLIENT_ID"),
    )


def _iot_certificate_issuer() -> AwsIotCertificateIssuer:
    client = boto3.client("iot", region_name=_region())
    try:
        endpoint = client.describe_endpoint(endpointType="iot:Data-ATS")["endpointAddress"]
    except Exception as error:
        raise RuntimeError("deployment device endpoint is unavailable") from error
    if not isinstance(endpoint, str):
        raise TypeError("deployment device endpoint is unavailable")
    return AwsIotCertificateIssuer(
        client,
        control_endpoint=endpoint,
        credential_role_alias_arn=_required_environment(
            "WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ALIAS_ARN"
        ),
    )


@lru_cache(maxsize=1)
def _human_handler() -> Callable[[Mapping[str, Any], object], Any]:
    database = _database_config()
    store = CloudRepositoryStore(database)
    cognito = _cognito_config()
    authenticator = CognitoHumanSessionAuthenticator(
        CognitoAccessTokenVerifier(cognito),
        InternalUserDirectory(database),
        create_cognito_status_client(cognito),
    )
    agent_authenticator = AgentRequestAuthenticator(store, policy=_agent_request_policy())
    secret_store = AwsSecretsManagerCredentialStore(
        boto3.client("secretsmanager", region_name=_region())
    )
    shadow_store = AwsIotDeviceShadowStore(_iot_data_client())
    health = AgentHealthService(store, agent_authenticator, shadow_store)
    objects = S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket=_required_environment("WAREHOUSE_VPC_EVIDENCE_BUCKET"),
            region=_region(),
            kms_key_arn=_required_environment("WAREHOUSE_VPC_EVIDENCE_KMS_KEY_ARN"),
        )
    )
    playback = EvidencePlaybackService(store, objects)
    pairing = PairingChallengeService(store)
    certificate_issuer = _iot_certificate_issuer()
    publication = ConfigurationPublicationService(store)
    acknowledgements = ConfigurationAcknowledgementService(store, agent_authenticator)
    trust = AgentTrustLifecycleService(store)

    return cast(
        Callable[[Mapping[str, Any], object], Any],
        create_lambda_handler(
            authenticator,
            pairing_service=pairing,
            credential_service=CameraCredentialService(store, secret_store),
            health_service=PlatformHealthService(store, health),
            administration_service=AdministrationService(store),
            setup_service=FacilitySetupService(store, pairing, certificate_issuer),
            operations_service=OperationsAdministrationService(
                store, publication, acknowledgements, trust, certificate_issuer
            ),
            setup_operations_service=CameraSetupOperationService(store),
            evidence_playback_service=playback,
            location_profile_service=CameraLocationProfileService(store),
            live_shadow_configuration_service=LiveShadowConfigurationService(store),
            camera_operation_service=CameraOperationProjectionService(store),
            live_review_service=LiveReviewService(store, playback_service=playback),
        ),
    )


def human_api_handler(event: Mapping[str, Any], context: object) -> Any:
    """Lazy API Gateway entry point for the fully composed human API."""

    with _COMPOSITION_LOCK:
        handler = _human_handler()
    return handler(event, context)


class _NoHumanSessionAuthenticator:
    """Fail closed if the agent-only REST API ever reaches a human route."""

    def authenticate(self, access_token: str) -> NoReturn:
        del access_token
        raise SessionAuthenticationError("The authenticated session is invalid.")


@lru_cache(maxsize=1)
def _agent_credential_handler() -> Callable[[Mapping[str, Any], object], Any]:
    store = CloudRepositoryStore(_database_config())
    authenticator = AgentRequestAuthenticator(store, policy=_agent_request_policy())
    secret_store = AwsSecretsManagerCredentialStore(
        boto3.client("secretsmanager", region_name=_region())
    )
    return cast(
        Callable[[Mapping[str, Any], object], Any],
        create_lambda_handler(
            _NoHumanSessionAuthenticator(),
            credential_delivery_service=CredentialDeliveryService(
                store,
                authenticator,
                secret_store,
                iam_role_arn=_required_environment(
                    "WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ARN"
                ),
            ),
        ),
    )


def agent_credential_handler(event: Mapping[str, Any], context: object) -> Any:
    """IoT-certificate-scoped IAM credential and lifecycle entry point."""

    with _COMPOSITION_LOCK:
        handler = _agent_credential_handler()
    return handler(event, context)


@dataclass(frozen=True, slots=True)
class _AgentIngressDisposition:
    accepted: bool
    should_execute: bool


class _AgentIngressRuntime:
    """Dispatch and publish without returning feature data to the IoT Rule."""

    def __init__(self, dispatcher: AgentFeatureDispatcher, publisher: Any) -> None:
        self._dispatcher = dispatcher
        self._publisher = publisher

    def handle(self, event: Mapping[str, Any]) -> _AgentIngressDisposition:
        result = self._dispatcher.handle(event)
        if result is None:
            return _AgentIngressDisposition(False, False)
        payload = cast(JsonValue, result.response.model_dump(mode="json"))
        try:
            self._publisher.publish(
                topic=result.response_topic,
                qos=1,
                payload=canonical_bytes(payload),
            )
        except Exception:  # noqa: BLE001 - SDK failures are redacted at the Lambda boundary.
            # AWS IoT retries the Rule/Lambda invocation. Feature services and
            # the response correlation are idempotent, so a lost publish never
            # becomes a false acknowledgement.
            raise RuntimeError("agent response publication is unavailable") from None
        return _AgentIngressDisposition(True, True)


@lru_cache(maxsize=1)
def _agent_handler() -> _AgentIngressRuntime:
    store = CloudRepositoryStore(_database_config())
    authenticator = AgentRequestAuthenticator(store, policy=_agent_request_policy())
    iot_data = _iot_data_client()
    setup_operations = CameraSetupOperationService(store)
    camera_operations = CameraOperationProjectionService(store)
    objects = S3EvidenceObjectStore(
        ObjectStoreConfig(
            bucket=_required_environment("WAREHOUSE_VPC_EVIDENCE_BUCKET"),
            region=_region(),
            kms_key_arn=_required_environment("WAREHOUSE_VPC_EVIDENCE_KMS_KEY_ARN"),
        )
    )
    dispatcher = AgentFeatureDispatcher(
        configurations=ConfigurationPollingService(store, authenticator),
        configuration_acknowledgements=ConfigurationAcknowledgementService(store, authenticator),
        setup_operations=SetupOperationPollingService(setup_operations, authenticator),
        setup_snapshots=SetupSnapshotDeliveryService(store, authenticator, objects),
        live_configurations=LiveConfigurationPollingService(store, authenticator),
        live_status=LiveStatusReportingService(camera_operations, authenticator),
        events=EventLifecycleIngestionService(store, authenticator),
        evidence=EvidenceObjectDeliveryService(store, authenticator, objects),
        health=AgentHealthService(
            store,
            authenticator,
            AwsIotDeviceShadowStore(iot_data),
        ),
    )
    return _AgentIngressRuntime(dispatcher, iot_data)


def agent_ingress_handler(event: Mapping[str, Any], context: object) -> dict[str, object]:
    """Broker-only entry point returning no feature response or provider detail."""

    del context
    with _COMPOSITION_LOCK:
        result = _agent_handler().handle(event)
    return {
        "accepted": result.accepted,
        "should_execute": result.should_execute,
    }


def migration_handler(event: Mapping[str, Any], context: object) -> dict[str, str]:
    """Explicit, database-serialized, forward-only schema migration entry point."""

    del context
    if not isinstance(event, Mapping) or set(event) - {"revision"}:
        raise RuntimeError("migration request is invalid")
    revision = event.get("revision", "head")
    if not isinstance(revision, str):
        raise TypeError("migration request is invalid")
    upgrade_database(_database_config(), revision=revision)
    return {"status": "completed"}


@lru_cache(maxsize=1)
def _tenant_bootstrap_handler() -> Callable[[Mapping[str, object], object], dict[str, str]]:
    database = _database_config()
    directory = create_cognito_tenant_bootstrap_directory(_cognito_config())
    return create_tenant_bootstrap_lambda_handler(
        TenantBootstrapService(CloudRepositoryStore(database), directory)
    )


def tenant_bootstrap_handler(event: Mapping[str, object], context: object) -> dict[str, str]:
    """Direct-IAM-only first-tenant bootstrap entry point."""

    with _COMPOSITION_LOCK:
        handler = _tenant_bootstrap_handler()
    return handler(event, context)


__all__ = [
    "agent_credential_handler",
    "agent_ingress_handler",
    "human_api_handler",
    "migration_handler",
    "tenant_bootstrap_handler",
]
