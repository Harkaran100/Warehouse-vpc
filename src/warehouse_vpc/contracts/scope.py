"""Complete tenant, facility, installation, and camera contract scopes."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field

from warehouse_vpc.contracts.identity import (
    AgentInstallationId,
    CameraId,
    FacilityId,
    OrganizationId,
    SiteAgentId,
)
from warehouse_vpc.contracts.model import ContractModel


class ScopeKind(StrEnum):
    ENROLLMENT = "enrollment"
    ORGANIZATION = "organization"
    FACILITY = "facility"
    AGENT_INSTALLATION = "agent_installation"
    CAMERA = "camera"


class EnrollmentScope(ContractModel):
    """Pending installation scope before tenant/facility authority exists."""

    scope_kind: Literal["enrollment"] = "enrollment"
    agent_installation_id: AgentInstallationId


class OrganizationScope(ContractModel):
    scope_kind: Literal["organization"] = "organization"
    organization_id: OrganizationId


class FacilityScope(ContractModel):
    scope_kind: Literal["facility"] = "facility"
    organization_id: OrganizationId
    facility_id: FacilityId


class AgentInstallationScope(ContractModel):
    scope_kind: Literal["agent_installation"] = "agent_installation"
    organization_id: OrganizationId
    facility_id: FacilityId
    site_agent_id: SiteAgentId
    agent_installation_id: AgentInstallationId


class CameraScope(ContractModel):
    scope_kind: Literal["camera"] = "camera"
    organization_id: OrganizationId
    facility_id: FacilityId
    site_agent_id: SiteAgentId
    agent_installation_id: AgentInstallationId
    camera_id: CameraId


type ContractScope = Annotated[
    EnrollmentScope | OrganizationScope | FacilityScope | AgentInstallationScope | CameraScope,
    Field(discriminator="scope_kind"),
]
