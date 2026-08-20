/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { FacilityId } from './FacilityId';
import type { OrganizationId } from './OrganizationId';
export type AdministrationOrganizationResponse = {
    assigned_facility_ids: Array<FacilityId>;
    display_name: string;
    is_organization_administrator: boolean;
    organization_id: OrganizationId;
};

