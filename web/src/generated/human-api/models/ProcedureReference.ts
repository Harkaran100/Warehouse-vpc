/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { BoundedVersion } from './BoundedVersion';
import type { Sha256Digest } from './Sha256Digest';
/**
 * The exact Phase 2 W-SAF-004 procedure revision.
 */
export type ProcedureReference = {
    content_hash: Sha256Digest;
    mode?: string;
    procedure_id: BoundedIdentifier;
    template_id?: string;
    version: BoundedVersion;
};

