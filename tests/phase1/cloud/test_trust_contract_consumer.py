import json
from pathlib import Path
from typing import Any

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
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.contracts.trust import EnrollmentClaim

_FIXTURE = Path(__file__).parents[1] / "contracts" / "fixtures" / "trust_spine.json"
_INVALID_FIXTURE = (
    Path(__file__).parents[1] / "contracts" / "fixtures" / "trust_spine_invalid.json"
)
_CORRELATION_ID = "corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def test_cloud_consumer_agrees_with_trust_spine_fixture() -> None:
    fixture: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    definition = ContractDefinition.model_validate(fixture["definition"])

    current = negotiate_contract(
        definition,
        AgentCapabilityAdvertisement.model_validate(fixture["current_agent"]),
        correlation_id=_CORRELATION_ID,
    )
    previous = negotiate_contract(
        definition,
        AgentCapabilityAdvertisement.model_validate(fixture["previous_agent"]),
        correlation_id=_CORRELATION_ID,
    )
    rejected = negotiate_contract(
        definition,
        AgentCapabilityAdvertisement.model_validate(fixture["unsupported_schema_agent"]),
        correlation_id=_CORRELATION_ID,
    )
    missing_capability = negotiate_contract(
        definition,
        AgentCapabilityAdvertisement.model_validate(fixture["missing_capability_agent"]),
        correlation_id=_CORRELATION_ID,
    )

    assert isinstance(current, CompatibleRepresentation)
    assert current.selected_schema_version == fixture["expected"]["current_version"]
    assert isinstance(previous, CompatibleRepresentation)
    assert previous.selected_schema_version == fixture["expected"]["previous_version"]
    assert isinstance(rejected, UpgradeRequired)
    assert rejected.error.code == fixture["expected"]["unsupported_schema_code"]
    assert rejected.preserve_active_configuration is True
    assert isinstance(missing_capability, UpgradeRequired)
    assert missing_capability.error.code == fixture["expected"]["missing_capability_code"]
    assert missing_capability.preserve_active_configuration is True
    assert (
        canonical_bytes(fixture["current_agent"]).decode()
        == fixture["expected"]["canonical_current_agent"]
    )
    assert (
        canonical_sha256(fixture["current_agent"])
        == fixture["expected"]["canonical_current_agent_sha256"]
    )


def test_cloud_consumer_rejects_every_invalid_trust_fixture() -> None:
    fixture: dict[str, Any] = json.loads(_INVALID_FIXTURE.read_text(encoding="utf-8"))

    with pytest.raises(ValidationError):
        AdvertisedContractSupport.model_validate(fixture["unsorted_versions"])
    with pytest.raises(ValidationError):
        AgentCapabilityAdvertisement.model_validate(fixture["unknown_agent_field"])
    with pytest.raises(ValidationError):
        EnrollmentClaim.model_validate(fixture["private_key_in_enrollment"])
    with pytest.raises(ValidationError):
        AgentInstallationScope.model_validate(fixture["incomplete_authenticated_scope"])
    with pytest.raises(ValidationError):
        SafeContractError.model_validate(fixture["unsafe_error_message"])
