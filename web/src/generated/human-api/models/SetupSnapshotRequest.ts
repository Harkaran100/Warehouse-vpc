/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { CredentialReference } from './CredentialReference';
import type { FrameSpace } from './FrameSpace';
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * One idempotent explicit snapshot request, serialized against monitoring.
 */
export type SetupSnapshotRequest = {
    credential: CredentialReference;
    expected_frame_space: FrameSpace;
    expires_at: UtcDateTime_Output;
    operation_id: OperationId;
    request_kind?: string;
    requested_at: UtcDateTime_Output;
    scope: CameraScope;
    successful_source_test_operation_id: OperationId;
};

