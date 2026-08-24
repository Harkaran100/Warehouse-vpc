/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CapabilityName } from './CapabilityName';
import type { SchemaVersion } from './SchemaVersion';
/**
 * Capability requirements for the new representation, not NON_LIVE v1.
 */
export type LiveShadowCompatibility = {
    maximum_schema_version?: SchemaVersion;
    minimum_schema_version?: SchemaVersion;
    required_capabilities?: Array<CapabilityName>;
};

