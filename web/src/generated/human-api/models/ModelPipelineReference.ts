/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
/**
 * An opaque, versioned inference/pipeline identity without accuracy claims.
 */
export type ModelPipelineReference = {
    model_id: BoundedIdentifier;
    model_version: BoundedIdentifier;
    pipeline_id: BoundedIdentifier;
    pipeline_version: BoundedIdentifier;
};

