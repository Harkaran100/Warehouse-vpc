"""Version and capability policy for provider-neutral edge/cloud contracts."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from warehouse_vpc.contracts.envelope import ContractName, OperationKind
from warehouse_vpc.contracts.errors import ErrorCode, FieldIssue, FieldIssueCode, SafeContractError
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import ScopeKind
from warehouse_vpc.contracts.versions import SchemaVersion

_CAPABILITY = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
_SOFTWARE_VERSION = re.compile(
    r"^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def _bounded_capability(value: str) -> str:
    if len(value) > 64 or _CAPABILITY.fullmatch(value) is None:
        raise ValueError("capability must be a lowercase token no longer than 64 characters")
    return value


def _software_version(value: str) -> str:
    if len(value) > 64 or _SOFTWARE_VERSION.fullmatch(value) is None:
        raise ValueError("agent software version must use bounded semantic-version syntax")
    return value


type CapabilityName = Annotated[
    str,
    StringConstraints(strict=True, max_length=64, pattern=_CAPABILITY),
    AfterValidator(_bounded_capability),
]
type AgentSoftwareVersion = Annotated[
    str,
    StringConstraints(strict=True, max_length=64, pattern=_SOFTWARE_VERSION),
    AfterValidator(_software_version),
]


class ContractDirection(StrEnum):
    EDGE_TO_CLOUD = "EDGE_TO_CLOUD"
    CLOUD_TO_EDGE = "CLOUD_TO_EDGE"


def _require_sorted_unique(values: tuple[str, ...], *, label: str) -> None:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{label} must be sorted and contain no duplicates")


class ContractRepresentation(ContractModel):
    """One supported wire representation and its execution requirements."""

    schema_version: SchemaVersion
    required_capabilities: tuple[CapabilityName, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def _validate_capabilities(self) -> ContractRepresentation:
        _require_sorted_unique(self.required_capabilities, label="required_capabilities")
        return self


class ContractDefinition(ContractModel):
    """Current and, when present, immediately previous approved representation."""

    contract_name: ContractName
    direction: ContractDirection
    operation_kind: OperationKind
    allowed_scope_kinds: tuple[ScopeKind, ...] = Field(min_length=1, max_length=5)
    representations: tuple[ContractRepresentation, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def _validate_policy(self) -> ContractDefinition:
        scope_values = tuple(scope.value for scope in self.allowed_scope_kinds)
        _require_sorted_unique(scope_values, label="allowed_scope_kinds")
        versions = tuple(item.schema_version for item in self.representations)
        if len(set(versions)) != len(versions) or tuple(sorted(versions, reverse=True)) != versions:
            raise ValueError(
                "representations must contain unique versions ordered newest to oldest"
            )
        return self

    @property
    def current_version(self) -> int:
        return self.representations[0].schema_version


class ContractCatalogue(ContractModel):
    """Extensible trust-spine policy keyed by contract name."""

    definitions: tuple[ContractDefinition, ...] = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _validate_names(self) -> ContractCatalogue:
        names = tuple(item.contract_name for item in self.definitions)
        if len(set(names)) != len(names):
            raise ValueError("contract catalogue names must be unique")
        if tuple(sorted(names)) != names:
            raise ValueError("contract catalogue definitions must be sorted by contract_name")
        return self

    def definition(self, contract_name: str) -> ContractDefinition | None:
        return next(
            (item for item in self.definitions if item.contract_name == contract_name),
            None,
        )


class AdvertisedContractSupport(ContractModel):
    contract_name: ContractName
    schema_versions: tuple[SchemaVersion, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _validate_versions(self) -> AdvertisedContractSupport:
        if (
            len(set(self.schema_versions)) != len(self.schema_versions)
            or tuple(sorted(self.schema_versions, reverse=True)) != self.schema_versions
        ):
            raise ValueError("advertised schema versions must be unique and newest-first")
        return self


class AgentCapabilityAdvertisement(ContractModel):
    """Agent-declared software, schema, and execution support."""

    agent_software_version: AgentSoftwareVersion
    supported_contracts: tuple[AdvertisedContractSupport, ...] = Field(
        min_length=1,
        max_length=128,
    )
    capabilities: tuple[CapabilityName, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def _validate_advertisement(self) -> AgentCapabilityAdvertisement:
        names = tuple(item.contract_name for item in self.supported_contracts)
        if len(set(names)) != len(names) or tuple(sorted(names)) != names:
            raise ValueError("supported_contracts must be unique and sorted by contract_name")
        _require_sorted_unique(self.capabilities, label="capabilities")
        return self

    def support_for(self, contract_name: str) -> AdvertisedContractSupport | None:
        return next(
            (item for item in self.supported_contracts if item.contract_name == contract_name),
            None,
        )


class CompatibleRepresentation(ContractModel):
    status: Literal["COMPATIBLE"] = "COMPATIBLE"
    contract_name: ContractName
    selected_schema_version: SchemaVersion


class UpgradeRequired(ContractModel):
    status: Literal["UPGRADE_REQUIRED"] = "UPGRADE_REQUIRED"
    contract_name: ContractName
    preserve_active_configuration: Literal[True] = True
    error: SafeContractError

    @model_validator(mode="after")
    def _validate_reason(self) -> UpgradeRequired:
        if self.error.code not in {
            ErrorCode.UNSUPPORTED_SCHEMA,
            ErrorCode.UNSUPPORTED_CAPABILITY,
        }:
            raise ValueError("UPGRADE_REQUIRED needs a schema or capability error")
        return self


type CompatibilityResult = Annotated[
    CompatibleRepresentation | UpgradeRequired,
    Field(discriminator="status"),
]


def negotiate_contract(
    definition: ContractDefinition,
    advertisement: AgentCapabilityAdvertisement,
    *,
    correlation_id: str,
) -> CompatibilityResult:
    """Choose the newest mutually supported representation or fail safely."""

    support = advertisement.support_for(definition.contract_name)
    if support is None:
        return UpgradeRequired(
            contract_name=definition.contract_name,
            error=SafeContractError.create(
                ErrorCode.UNSUPPORTED_SCHEMA,
                correlation_id,
                issues=(FieldIssue(path="supported_contracts", code=FieldIssueCode.UNSUPPORTED),),
            ),
        )

    advertised_versions = set(support.schema_versions)
    capabilities = set(advertisement.capabilities)
    compatible_version_exists = False
    for representation in definition.representations:
        if representation.schema_version not in advertised_versions:
            continue
        compatible_version_exists = True
        if set(representation.required_capabilities).issubset(capabilities):
            return CompatibleRepresentation(
                contract_name=definition.contract_name,
                selected_schema_version=representation.schema_version,
            )

    code = (
        ErrorCode.UNSUPPORTED_CAPABILITY
        if compatible_version_exists
        else ErrorCode.UNSUPPORTED_SCHEMA
    )
    issue_path = "capabilities" if compatible_version_exists else "supported_contracts"
    return UpgradeRequired(
        contract_name=definition.contract_name,
        error=SafeContractError.create(
            code,
            correlation_id,
            issues=(FieldIssue(path=issue_path, code=FieldIssueCode.UNSUPPORTED),),
        ),
    )
