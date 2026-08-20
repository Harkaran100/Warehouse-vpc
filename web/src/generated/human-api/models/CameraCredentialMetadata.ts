/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraId } from './CameraId';
import type { CredentialId } from './CredentialId';
import type { FacilityScope } from './FacilityScope';
import type { UtcDateTime } from './UtcDateTime';
/**
 * Safe credential metadata; no RTSP URI or plaintext secret is representable.
 */
export type CameraCredentialMetadata = {
    camera_id: CameraId;
    credential_id: CredentialId;
    credential_version: number;
    rotated_at: UtcDateTime;
    scope: FacilityScope;
    username_hint: string;
};

