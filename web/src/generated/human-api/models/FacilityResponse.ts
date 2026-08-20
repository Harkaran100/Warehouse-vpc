/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { FacilityId } from './FacilityId';
import type { OrganizationId } from './OrganizationId';
/**
 * One server-authorized facility projection for the administration UI.
 */
export type FacilityResponse = {
    display_name: string;
    facility_id: FacilityId;
    organization_id: OrganizationId;
    time_zone: string;
};

