/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { BoundedVersion } from './BoundedVersion';
import type { EvidenceObjectKind } from './EvidenceObjectKind';
import type { Sha256Digest } from './Sha256Digest';
/**
 * The founder-approved narrow evidence policy, identified not reproduced.
 */
export type EvidencePolicyReference = {
    allowed_object_kinds?: Array<EvidenceObjectKind>;
    content_hash: Sha256Digest;
    media_retention_days?: number;
    metadata_retention_months?: number;
    policy_id: BoundedIdentifier;
    version: BoundedVersion;
};

