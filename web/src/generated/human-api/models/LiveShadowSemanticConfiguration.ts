/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { CredentialReference } from './CredentialReference';
import type { EvidencePolicyReference } from './EvidencePolicyReference';
import type { FrameSpace } from './FrameSpace';
import type { LocationProfileReference } from './LocationProfileReference';
import type { ModelPipelineReference } from './ModelPipelineReference';
import type { ProcedureReference } from './ProcedureReference';
import type { ThresholdPolicyReference } from './ThresholdPolicyReference';
/**
 * Every fact whose change invalidates an existing procedure confirmation.
 */
export type LiveShadowSemanticConfiguration = {
    credential: CredentialReference;
    evidence_policy: EvidencePolicyReference;
    frame_space: FrameSpace;
    location_profile: LocationProfileReference;
    model_pipeline: ModelPipelineReference;
    procedure: ProcedureReference;
    scope: CameraScope;
    threshold_policy: ThresholdPolicyReference;
};

