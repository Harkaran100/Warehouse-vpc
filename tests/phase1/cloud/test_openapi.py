from __future__ import annotations

import json
from pathlib import Path

from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_ARTIFACT = REPOSITORY_ROOT / "contracts" / "openapi" / "human-api-v1.json"


class _SchemaAuthenticator:
    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        del access_token
        raise AssertionError("OpenAPI generation must not authenticate")


class _SchemaAdministrationService:
    def context(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute administration services")

    def list_facilities(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute administration services")

    def create_facility(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute administration services")

    def get_facility(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute administration services")


class _SchemaCredentialService:
    def create(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute credential services")

    def replace(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute credential services")

    def revoke(self, **kwargs: object) -> None:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute credential services")


class _SchemaHealthService:
    def get(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute health services")

    def list_for_facility(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute health services")


class _SchemaOperationsService:
    def configuration_view(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute operations services")

    def publish_configuration(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute operations services")

    def rollback_configuration(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute operations services")

    def list_audit(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute operations services")

    def revoke_agent(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("OpenAPI generation must not execute operations services")


def _render(schema: dict[str, object]) -> bytes:
    return (json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def test_checked_in_openapi_is_deterministic_and_current() -> None:
    schema = create_human_api(
        _SchemaAuthenticator(),
        administration_service=_SchemaAdministrationService(),  # type: ignore[arg-type]
        credential_service=_SchemaCredentialService(),  # type: ignore[arg-type]
        health_service=_SchemaHealthService(),  # type: ignore[arg-type]
        setup_service=object(),  # type: ignore[arg-type]
        operations_service=_SchemaOperationsService(),  # type: ignore[arg-type]
        setup_operations_service=object(),  # type: ignore[arg-type]
        evidence_playback_service=object(),  # type: ignore[arg-type]
        location_profile_service=object(),  # type: ignore[arg-type]
        live_shadow_configuration_service=object(),  # type: ignore[arg-type]
        camera_operation_service=object(),  # type: ignore[arg-type]
        live_review_service=object(),  # type: ignore[arg-type]
    ).openapi()
    assert OPENAPI_ARTIFACT.read_bytes() == _render(schema)


def test_openapi_has_one_versioned_authenticated_human_surface_without_agent_authority() -> None:
    schema = json.loads(OPENAPI_ARTIFACT.read_text())
    assert set(schema["paths"]) == {
        "/api/v1/session",
        "/api/v1/administration/context",
        "/api/v1/organizations/{organization_id}/facilities",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/setup",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents/{site_agent_id}/pairing-challenges",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/confirm",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras",
        "/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/health",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/{agent_installation_id}/health",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration/{configuration_bundle_id}/rollback",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/audit",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/source-test",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/snapshot",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/cancel",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/snapshot-playback-grant",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles/{location_profile_id}/versions/{version}",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/preview",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/confirmations",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/configurations",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/control",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/operation",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/coverage-gaps",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-reviews",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/reviews",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/playback-grant",
        "/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-report",
    }
    operation = schema["paths"]["/api/v1/session"]["get"]
    assert operation["operationId"] == "getAuthenticatedSession"
    assert operation["security"] == [{"HTTPBearer": []}]
    assert set(operation["responses"]) == {"200", "401", "500", "503"}

    rendered = OPENAPI_ARTIFACT.read_text().lower()
    assert "access_token" not in rendered
    assert "/api/v1/agent/" not in rendered
    assert "/signup" not in rendered
