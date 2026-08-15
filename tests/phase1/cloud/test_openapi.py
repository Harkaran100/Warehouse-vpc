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


def _render(schema: dict[str, object]) -> bytes:
    return (json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def test_checked_in_openapi_is_deterministic_and_current() -> None:
    schema = create_human_api(_SchemaAuthenticator()).openapi()
    assert OPENAPI_ARTIFACT.read_bytes() == _render(schema)


def test_openapi_has_one_versioned_authenticated_surface_without_tenant_authority() -> None:
    schema = json.loads(OPENAPI_ARTIFACT.read_text())
    assert set(schema["paths"]) == {"/api/v1/session"}
    operation = schema["paths"]["/api/v1/session"]["get"]
    assert operation["operationId"] == "getAuthenticatedSession"
    assert operation["security"] == [{"HTTPBearer": []}]
    assert set(operation["responses"]) == {"200", "401", "500", "503"}

    rendered = OPENAPI_ARTIFACT.read_text().lower()
    assert "access_token" not in rendered
    assert "organization_id" not in rendered
    assert "facility_id" not in rendered
    assert "/signup" not in rendered
