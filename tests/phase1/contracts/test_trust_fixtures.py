import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    CompatibleRepresentation,
    ContractDefinition,
    UpgradeRequired,
    negotiate_contract,
)
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.trust import EnrollmentClaim

_FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        json.loads((_FIXTURES / name).read_text(encoding="utf-8")),
    )


def test_golden_fixture_proves_current_previous_and_safe_incompatibility() -> None:
    fixture = _load("trust_spine.json")
    definition = ContractDefinition.model_validate(fixture["definition"])
    correlation_id = new_identity(IdentityKind.CORRELATION)

    current = AgentCapabilityAdvertisement.model_validate(fixture["current_agent"])
    current_result = negotiate_contract(
        definition,
        current,
        correlation_id=correlation_id,
    )
    assert isinstance(current_result, CompatibleRepresentation)
    assert current_result.selected_schema_version == fixture["expected"]["current_version"]
    assert (
        canonical_bytes(fixture["current_agent"]).decode("utf-8")
        == fixture["expected"]["canonical_current_agent"]
    )
    assert (
        canonical_sha256(fixture["current_agent"])
        == fixture["expected"]["canonical_current_agent_sha256"]
    )

    previous = AgentCapabilityAdvertisement.model_validate(fixture["previous_agent"])
    previous_result = negotiate_contract(
        definition,
        previous,
        correlation_id=correlation_id,
    )
    assert isinstance(previous_result, CompatibleRepresentation)
    assert previous_result.selected_schema_version == fixture["expected"]["previous_version"]

    for fixture_key, expected_key in (
        ("unsupported_schema_agent", "unsupported_schema_code"),
        ("missing_capability_agent", "missing_capability_code"),
    ):
        result = negotiate_contract(
            definition,
            AgentCapabilityAdvertisement.model_validate(fixture[fixture_key]),
            correlation_id=correlation_id,
        )
        assert isinstance(result, UpgradeRequired)
        assert result.error.code == fixture["expected"][expected_key]
        assert result.preserve_active_configuration is True


def test_redacted_invalid_fixtures_fail_closed() -> None:
    fixture = _load("trust_spine_invalid.json")

    with pytest.raises(ValidationError, match="newest-first"):
        AdvertisedContractSupport.model_validate(fixture["unsorted_versions"])
    with pytest.raises(ValidationError, match="extra_forbidden"):
        AgentCapabilityAdvertisement.model_validate(fixture["unknown_agent_field"])
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EnrollmentClaim.model_validate(fixture["private_key_in_enrollment"])
    with pytest.raises(ValidationError, match="organization_id"):
        AgentInstallationScope.model_validate(fixture["incomplete_authenticated_scope"])
    with pytest.raises(ValidationError, match="allowlisted"):
        SafeContractError.model_validate(fixture["unsafe_error_message"])

    raw = json.dumps(fixture).lower()
    assert "rtsp://" not in raw
    assert "password" not in raw
    assert "begin private key" not in raw
    assert "[redacted" in raw


def test_safe_error_codes_used_by_fixtures_are_allowlisted() -> None:
    assert ErrorCode.UNSUPPORTED_SCHEMA.value == "UNSUPPORTED_SCHEMA"
    assert ErrorCode.UNSUPPORTED_CAPABILITY.value == "UNSUPPORTED_CAPABILITY"
