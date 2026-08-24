/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { SetupSnapshotRequest } from './SetupSnapshotRequest';
import type { SetupSnapshotResult } from './SetupSnapshotResult';
import type { SourceTestRequest } from './SourceTestRequest';
import type { SourceTestResult } from './SourceTestResult';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Secret- and media-free setup operation projection for a Site Administrator.
 */
export type CameraSetupOperationResponse = {
    completed_at: (UtcDateTime_Output | null);
    request: (SourceTestRequest | SetupSnapshotRequest);
    result: (SourceTestResult | SetupSnapshotResult | null);
    status: string;
};

