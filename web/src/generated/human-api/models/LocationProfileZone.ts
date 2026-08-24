/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { PixelPoint } from './PixelPoint';
/**
 * A named bounded polygon; server-side storage validates its topology.
 */
export type LocationProfileZone = {
    name: string;
    polygon: Array<PixelPoint>;
    purpose: 'arrival' | 'dock' | 'staging' | 'restricted' | 'aisle' | 'exit' | 'other';
    zone_id: BoundedIdentifier;
};

