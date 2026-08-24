/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraCoverageGapResponse } from './CameraCoverageGapResponse';
import type { CameraOperationalObservation } from './CameraOperationalObservation';
import type { ClockSafetyCondition } from './ClockSafetyCondition';
import type { LocationProfileReference } from './LocationProfileReference';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Current camera operation state derived by the server from bounded reports.
 */
export type CameraOperationResponse = {
    clock_safety: ClockSafetyCondition;
    error_code: (string | null);
    freshness: string;
    location_profile: LocationProfileReference;
    observation: CameraOperationalObservation;
    open_gap: (CameraCoverageGapResponse | null);
    received_at: UtcDateTime_Output;
};

