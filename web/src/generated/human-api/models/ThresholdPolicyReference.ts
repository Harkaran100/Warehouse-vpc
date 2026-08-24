/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { BoundedVersion } from './BoundedVersion';
import type { Sha256Digest } from './Sha256Digest';
/**
 * The immutable detection/event threshold policy requiring reconfirmation.
 */
export type ThresholdPolicyReference = {
    content_hash: Sha256Digest;
    policy_id: BoundedIdentifier;
    version: BoundedVersion;
};

