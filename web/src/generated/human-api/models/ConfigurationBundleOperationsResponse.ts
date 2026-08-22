/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraId } from './CameraId';
import type { CredentialId } from './CredentialId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type ConfigurationBundleOperationsResponse = {
    camera_ids: Array<CameraId>;
    configuration_bundle_id: string;
    configuration_version: number;
    content_digest: string;
    credential_ids: Array<CredentialId>;
    is_rollback_eligible: boolean;
    is_selected: boolean;
    published_at: UtcDateTime_Output;
};

