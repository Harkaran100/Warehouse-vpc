/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { CoverageGapReason } from './CoverageGapReason';
import type { StreamSessionId } from './StreamSessionId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * A finite or open interval which is explicitly not observable coverage.
 */
export type CoverageGap = {
    ended_at?: (UtcDateTime_Output | null);
    prior_stream_session_id?: (StreamSessionId | null);
    reason: CoverageGapReason;
    scope: CameraScope;
    started_at: UtcDateTime_Output;
};

