/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedVersion } from './BoundedVersion';
import type { ConfigurationBundleId } from './ConfigurationBundleId';
import type { DesiredLiveState } from './DesiredLiveState';
import type { ExecutableLocationProfileContent } from './ExecutableLocationProfileContent';
import type { LiveShadowCompatibility } from './LiveShadowCompatibility';
import type { LiveShadowSemanticConfiguration } from './LiveShadowSemanticConfiguration';
import type { LiveThresholdPolicyContent } from './LiveThresholdPolicyContent';
import type { ProcedureConfirmationReference } from './ProcedureConfirmationReference';
import type { Sha256Digest } from './Sha256Digest';
/**
 * Immutable desired state whose confirmation cannot outlive semantic changes.
 */
export type LiveShadowConfigurationBundle = {
    compatibility?: LiveShadowCompatibility;
    configuration_bundle_id: ConfigurationBundleId;
    configuration_version: BoundedVersion;
    confirmation: ProcedureConfirmationReference;
    content_digest: Sha256Digest;
    desired_state: DesiredLiveState;
    location_profile_content: ExecutableLocationProfileContent;
    semantic_configuration: LiveShadowSemanticConfiguration;
    semantic_digest: Sha256Digest;
    threshold_policy_content?: LiveThresholdPolicyContent;
};

