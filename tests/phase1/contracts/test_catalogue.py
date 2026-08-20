import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
    CompatibleRepresentation,
    ContractCatalogue,
    ContractDefinition,
    ContractDirection,
    ContractRepresentation,
    UpgradeRequired,
    negotiate_contract,
)
from warehouse_vpc.contracts.errors import ErrorCode
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.scope import ScopeKind
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE


def _definition() -> ContractDefinition:
    return ContractDefinition(
        contract_name="test.feature",
        direction=ContractDirection.CLOUD_TO_EDGE,
        operation_kind="test_feature",
        allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
        representations=(
            ContractRepresentation(
                schema_version=2,
                required_capabilities=("test.feature.v2",),
            ),
            ContractRepresentation(schema_version=1),
        ),
    )


def _advertisement(
    versions: tuple[int, ...],
    capabilities: tuple[str, ...] = (),
) -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.2.3",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="test.feature",
                schema_versions=versions,
            ),
        ),
        capabilities=capabilities,
    )


def test_trust_catalogue_has_only_current_contracts_and_can_be_extended() -> None:
    names = tuple(item.contract_name for item in TRUST_CONTRACT_CATALOGUE.definitions)
    assert names == tuple(sorted(names))
    assert all(1 <= len(item.representations) <= 2 for item in TRUST_CONTRACT_CATALOGUE.definitions)
    assert all(
        tuple(item.schema_version for item in definition.representations)
        == tuple(sorted((item.schema_version for item in definition.representations), reverse=True))
        for definition in TRUST_CONTRACT_CATALOGUE.definitions
    )

    extended = ContractCatalogue(
        definitions=tuple(
            sorted(
                (*TRUST_CONTRACT_CATALOGUE.definitions, _definition()),
                key=lambda item: item.contract_name,
            )
        )
    )
    assert extended.definition("test.feature") == _definition()


def test_negotiation_selects_newest_mutual_representation() -> None:
    result = negotiate_contract(
        _definition(),
        _advertisement((2, 1), ("test.feature.v2", "unknown.future.capability")),
        correlation_id=new_identity(IdentityKind.CORRELATION),
    )

    assert isinstance(result, CompatibleRepresentation)
    assert result.selected_schema_version == 2


def test_negotiation_falls_back_to_previous_approved_representation() -> None:
    result = negotiate_contract(
        _definition(),
        _advertisement((2, 1)),
        correlation_id=new_identity(IdentityKind.CORRELATION),
    )

    assert isinstance(result, CompatibleRepresentation)
    assert result.selected_schema_version == 1


@pytest.mark.parametrize(
    ("advertisement", "expected_code"),
    [
        (_advertisement((3,)), ErrorCode.UNSUPPORTED_SCHEMA),
        (_advertisement((2,)), ErrorCode.UNSUPPORTED_CAPABILITY),
    ],
)
def test_incompatible_agent_requires_upgrade_and_preserves_active_configuration(
    advertisement: AgentCapabilityAdvertisement,
    expected_code: ErrorCode,
) -> None:
    result = negotiate_contract(
        _definition(),
        advertisement,
        correlation_id=new_identity(IdentityKind.CORRELATION),
    )

    assert isinstance(result, UpgradeRequired)
    assert result.error.code is expected_code
    assert result.preserve_active_configuration is True


def test_catalogue_and_advertisement_reject_ambiguous_order_or_duplicates() -> None:
    with pytest.raises(ValidationError, match="newest-first"):
        AdvertisedContractSupport(contract_name="test.feature", schema_versions=(1, 2))

    with pytest.raises(ValidationError, match="sorted"):
        AgentCapabilityAdvertisement(
            agent_software_version="1.0.0",
            supported_contracts=(
                AdvertisedContractSupport(
                    contract_name="trust.agent_request",
                    schema_versions=(1,),
                ),
            ),
            capabilities=("z.capability", "a.capability"),
        )

    with pytest.raises(ValidationError, match="newest to oldest"):
        ContractDefinition(
            contract_name="test.feature",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="test_feature",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(
                ContractRepresentation(schema_version=1),
                ContractRepresentation(schema_version=2),
            ),
        )


@pytest.mark.parametrize(
    "value",
    ["1", "v1.2.3", "01.2.3", "1.2", "1.2.03", "1.2.3-..", "1.2.3-01"],
)
def test_agent_software_version_is_strict_semver(value: str) -> None:
    with pytest.raises(ValidationError, match="agent_software_version"):
        AgentCapabilityAdvertisement(
            agent_software_version=value,
            supported_contracts=(
                AdvertisedContractSupport(
                    contract_name="trust.agent_request",
                    schema_versions=(1,),
                ),
            ),
        )


def test_agent_software_version_accepts_bounded_semver_metadata() -> None:
    advertisement = AgentCapabilityAdvertisement(
        agent_software_version="1.2.3-rc.1+build.5",
        supported_contracts=(
            AdvertisedContractSupport(
                contract_name="trust.agent_request",
                schema_versions=(1,),
            ),
        ),
    )

    assert advertisement.agent_software_version == "1.2.3-rc.1+build.5"
