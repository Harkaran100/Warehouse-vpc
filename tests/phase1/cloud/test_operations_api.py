"""P1-038 human operations HTTP adapter tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.audit import AuditPayload, AuditRecord, AuditResult, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.configuration import PublishedConfigurationBundle
from warehouse_vpc.cloud.operations import (
    ConfigurationBundleOperationsView,
    ConfigurationOperationsView,
)
from warehouse_vpc.cloud.trust_lifecycle import RevocationResult
from warehouse_vpc.contracts.configuration import (
    ConfigurationBundle,
    ConfigurationCompatibility,
    ConfigurationDraft,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ORG = "org_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
FAC = "fac_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
AGENT = "agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
INSTALLATION = "inst_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CAMERA = "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CREDENTIAL = "cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CONFIGURATION = "cfg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OPERATION = "op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
USER = "usr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
TOKEN = "synthetic.operations.token"  # noqa: S105 - deliberate test credential
NOW = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)


class _Authenticator:
    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        assert access_token == TOKEN
        return AuthenticatedHumanSession(
            user_id=USER,
            issued_at=NOW - timedelta(minutes=1),
            expires_at=NOW + timedelta(minutes=14),
            authenticated_at=NOW - timedelta(hours=1),
        )


def _view() -> ConfigurationOperationsView:
    return ConfigurationOperationsView(
        agent_installation_id=INSTALLATION,
        site_agent_id=AGENT,
        selected_bundle_id=CONFIGURATION,
        delivery_status="DELIVERED",
        application_status="APPLIED",
        acknowledgement_received_at=NOW,
        stale_acknowledgement_count=1,
        latest_stale_acknowledgement_received_at=NOW - timedelta(minutes=1),
        bundles=(
            ConfigurationBundleOperationsView(
                configuration_bundle_id=CONFIGURATION,
                configuration_version=2,
                content_digest="a" * 64,
                camera_ids=(CAMERA,),
                credential_ids=(CREDENTIAL,),
                published_at=NOW,
                is_selected=True,
                is_rollback_eligible=False,
            ),
        ),
    )


class _Operations:
    def __init__(self) -> None:
        self.scopes: list[FacilityScope] = []
        self.publish_inputs: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = []

    def configuration_view(self, *, scope: FacilityScope, **kwargs: object) -> ConfigurationOperationsView:
        del kwargs
        self.scopes.append(scope)
        return _view()

    def publish_configuration(
        self,
        *,
        scope: FacilityScope,
        agent_installation_id: str,
        camera_ids: tuple[str, ...],
        credential_ids: tuple[str, ...],
        **kwargs: object,
    ) -> PublishedConfigurationBundle:
        del kwargs
        self.scopes.append(scope)
        self.publish_inputs.append((agent_installation_id, camera_ids, credential_ids))
        draft = ConfigurationDraft(
            scope=AgentInstallationScope(
                organization_id=ORG,
                facility_id=FAC,
                site_agent_id=AGENT,
                agent_installation_id=INSTALLATION,
            ),
            compatibility=ConfigurationCompatibility(
                minimum_schema_version=1,
                maximum_schema_version=1,
                required_capabilities=("configuration.non-live",),
            ),
            camera_ids=camera_ids,
            credential_ids=credential_ids,
        )
        bundle = ConfigurationBundle(
            configuration_bundle_id=CONFIGURATION,
            configuration_version=2,
            content_digest=draft.content_digest,
            draft=draft,
        )
        return PublishedConfigurationBundle(bundle=bundle, published_at=NOW, duplicate=False)

    def rollback_configuration(self, **kwargs: object) -> ConfigurationBundle:
        del kwargs
        return self.publish_configuration(
            scope=FacilityScope(organization_id=ORG, facility_id=FAC),
            agent_installation_id=INSTALLATION,
            camera_ids=(CAMERA,),
            credential_ids=(CREDENTIAL,),
        ).bundle

    def list_audit(self, *, scope: FacilityScope, **kwargs: object) -> tuple[AuditRecord, ...]:
        del kwargs
        self.scopes.append(scope)
        return (
            AuditRecord(
                operation_id=OPERATION,
                organization_id=ORG,
                facility_id=FAC,
                actor_user_id=USER,
                action=HumanAction.CONFIGURATION_PUBLISH,
                target=AuditTarget("agent-installation", INSTALLATION),
                result=AuditResult.SUCCEEDED,
                payload=AuditPayload.create({"agent_installation_id": INSTALLATION}),
                occurred_at=NOW,
                created_at=NOW,
                schema_version=1,
            ),
        )

    def revoke_agent(self, *, scope: FacilityScope, **kwargs: object) -> RevocationResult:
        del kwargs
        self.scopes.append(scope)
        return RevocationResult(operation_id=OPERATION, complete=False)


def test_operations_routes_use_path_scope_and_never_expose_provider_material() -> None:
    operations = _Operations()
    client = TestClient(create_human_api(_Authenticator(), operations_service=operations))  # type: ignore[arg-type]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    prefix = f"/api/v1/organizations/{ORG}/facilities/{FAC}/agent-installations/{INSTALLATION}"

    configuration = client.get(f"{prefix}/configuration", headers=headers)
    assert configuration.status_code == 200
    assert configuration.json()["application_status"] == "APPLIED"
    assert configuration.json()["stale_acknowledgement_count"] == 1

    published = client.post(
        f"{prefix}/configuration",
        headers=headers,
        json={"camera_ids": [CAMERA], "credential_ids": [CREDENTIAL]},
    )
    assert published.status_code == 200
    assert published.json()["is_selected"] is True
    assert operations.publish_inputs == [(INSTALLATION, (CAMERA,), (CREDENTIAL,))]

    audit = client.get(
        f"/api/v1/organizations/{ORG}/facilities/{FAC}/audit?limit=1",
        headers=headers,
    )
    assert audit.status_code == 200
    assert audit.json()[0]["payload"] == {"agent_installation_id": INSTALLATION}

    revoked = client.delete(prefix, headers=headers)
    assert revoked.status_code == 200
    assert revoked.json() == {"operation_id": OPERATION, "complete": False}
    assert "certificate" not in revoked.text.lower()
    assert all(scope == FacilityScope(organization_id=ORG, facility_id=FAC) for scope in operations.scopes)


def test_operations_reject_partial_or_invalid_audit_cursor_and_unknown_publish_fields() -> None:
    client = TestClient(create_human_api(_Authenticator(), operations_service=_Operations()))  # type: ignore[arg-type]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    prefix = f"/api/v1/organizations/{ORG}/facilities/{FAC}"
    partial = client.get(f"{prefix}/audit?before_operation_id={OPERATION}", headers=headers)
    assert partial.status_code == 422
    malformed = client.post(
        f"{prefix}/agent-installations/{INSTALLATION}/configuration",
        headers=headers,
        json={"camera_ids": [], "unexpected": True},
    )
    assert malformed.status_code == 422
