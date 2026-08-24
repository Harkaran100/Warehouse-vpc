/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { CredentialReference } from './CredentialReference';
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * One idempotent edge-polled setup test; it cannot carry source material.
 */
export type SourceTestRequest = {
    credential: CredentialReference;
    expires_at: UtcDateTime_Output;
    operation_id: OperationId;
    request_kind?: string;
    requested_at: UtcDateTime_Output;
    scope: CameraScope;
};

