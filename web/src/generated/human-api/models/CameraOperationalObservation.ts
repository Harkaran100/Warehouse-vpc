/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraObservedState } from './CameraObservedState';
import type { CameraScope } from './CameraScope';
import type { ConfigurationBundleId } from './ConfigurationBundleId';
import type { DesiredLiveState } from './DesiredLiveState';
import type { SafeContractError } from './SafeContractError';
import type { Sha256Digest } from './Sha256Digest';
import type { StreamSessionId } from './StreamSessionId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Requested and acknowledged state plus one bounded current observation.
 */
export type CameraOperationalObservation = {
    acknowledged_state?: (DesiredLiveState | null);
    configuration_bundle_id?: (ConfigurationBundleId | null);
    configuration_content_digest?: (Sha256Digest | null);
    error?: (SafeContractError | null);
    observed_at: UtcDateTime_Output;
    observed_state: CameraObservedState;
    requested_state: DesiredLiveState;
    scope: CameraScope;
    stream_session_id?: (StreamSessionId | null);
};

