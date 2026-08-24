/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AgentInstallationId } from './AgentInstallationId';
import type { CameraId } from './CameraId';
import type { FacilityId } from './FacilityId';
import type { OrganizationId } from './OrganizationId';
import type { SiteAgentId } from './SiteAgentId';
export type CameraScope = {
    agent_installation_id: AgentInstallationId;
    camera_id: CameraId;
    facility_id: FacilityId;
    organization_id: OrganizationId;
    scope_kind?: string;
    site_agent_id: SiteAgentId;
};

