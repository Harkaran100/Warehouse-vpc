/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedVersion } from './BoundedVersion';
import type { CredentialId } from './CredentialId';
/**
 * A secret-free reference to the exact credential revision an edge resolves.
 */
export type CredentialReference = {
    credential_id: CredentialId;
    credential_version: BoundedVersion;
};

