"""Write or verify the deterministic Phase 1 human API OpenAPI artifact."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = REPOSITORY_ROOT / "contracts" / "openapi" / "human-api-v1.json"


class _SchemaOnlyAuthenticator:
    def authenticate(self, access_token: str) -> AuthenticatedHumanSession:
        del access_token
        raise RuntimeError("the schema-only authenticator must never execute")


class _SchemaOnlyAdministrationService:
    """Route dependency used only to render the non-executing OpenAPI surface."""

    def context(self, *, session: AuthenticatedHumanSession) -> tuple[object, ...]:
        del session
        raise RuntimeError("the schema-only administration service must never execute")

    def list_facilities(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise RuntimeError("the schema-only administration service must never execute")

    def create_facility(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only administration service must never execute")

    def get_facility(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only administration service must never execute")


class _SchemaOnlyCredentialService:
    def create(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only credential service must never execute")

    def replace(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only credential service must never execute")

    def revoke(self, **kwargs: object) -> None:
        del kwargs
        raise RuntimeError("the schema-only credential service must never execute")


class _SchemaOnlyHealthService:
    def get(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only health service must never execute")

    def list_for_facility(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise RuntimeError("the schema-only health service must never execute")


class _SchemaOnlyOperationsService:
    def configuration_view(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only operations service must never execute")

    def publish_configuration(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only operations service must never execute")

    def rollback_configuration(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only operations service must never execute")

    def list_audit(self, **kwargs: object) -> tuple[object, ...]:
        del kwargs
        raise RuntimeError("the schema-only operations service must never execute")

    def revoke_agent(self, **kwargs: object) -> object:
        del kwargs
        raise RuntimeError("the schema-only operations service must never execute")


def render_openapi() -> bytes:
    schema = create_human_api(
        _SchemaOnlyAuthenticator(),
        administration_service=_SchemaOnlyAdministrationService(),  # type: ignore[arg-type]
        credential_service=_SchemaOnlyCredentialService(),  # type: ignore[arg-type]
        health_service=_SchemaOnlyHealthService(),  # type: ignore[arg-type]
        setup_service=object(),  # type: ignore[arg-type]
        operations_service=_SchemaOnlyOperationsService(),  # type: ignore[arg-type]
        setup_operations_service=object(),  # type: ignore[arg-type]
        evidence_playback_service=object(),  # type: ignore[arg-type]
        location_profile_service=object(),  # type: ignore[arg-type]
        live_shadow_configuration_service=object(),  # type: ignore[arg-type]
        camera_operation_service=object(),  # type: ignore[arg-type]
        live_review_service=object(),  # type: ignore[arg-type]
    ).openapi()
    return (json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="fail if the artifact has drifted")
    action.add_argument(
        "--write", action="store_true", help="replace the artifact deterministically"
    )
    args = parser.parse_args()
    rendered = render_openapi()
    if args.write:
        ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
        ARTIFACT.write_bytes(rendered)
        return 0
    try:
        current = ARTIFACT.read_bytes()
    except FileNotFoundError:
        print(f"OpenAPI artifact is missing: {ARTIFACT.relative_to(REPOSITORY_ROOT)}")
        return 1
    if current != rendered:
        print("OpenAPI artifact drifted; run `make openapi-write` and review the diff.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
