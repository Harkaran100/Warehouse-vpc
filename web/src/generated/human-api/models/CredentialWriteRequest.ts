/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OrganizationId } from './OrganizationId';
/**
 * Write-only request; `SecretStr` prevents accidental model representation.
 */
export type CredentialWriteRequest = {
    organization_id: OrganizationId;
    rtsp_uri: string;
    username_hint: string;
};

