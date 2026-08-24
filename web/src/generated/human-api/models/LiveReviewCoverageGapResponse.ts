/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type LiveReviewCoverageGapResponse = {
    ended_at: (UtcDateTime_Output | null);
    gap_operation_id: OperationId;
    reason: string;
    started_at: UtcDateTime_Output;
};

