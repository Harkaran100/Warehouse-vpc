/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { FrameSpace } from './FrameSpace';
import type { PositiveMilliseconds } from './PositiveMilliseconds';
import type { SourceCodec } from './SourceCodec';
/**
 * Safe sampled source facts, deliberately excluding samples and frame bytes.
 */
export type SourceTestFacts = {
    codec: SourceCodec;
    frame_space: FrameSpace;
    sampled_cadence_milliseconds: PositiveMilliseconds;
    sampled_frame_count: number;
};

