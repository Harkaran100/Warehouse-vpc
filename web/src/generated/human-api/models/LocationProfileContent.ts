/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { LocationProfileZone } from './LocationProfileZone';
/**
 * Stable, W-SAF-004-compatible semantic content selected for one camera.
 */
export type LocationProfileContent = {
    location_profile_id: BoundedIdentifier;
    procedure_template_id?: string;
    zones: Array<LocationProfileZone>;
};

