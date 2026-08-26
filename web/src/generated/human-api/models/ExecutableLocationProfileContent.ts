/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { EvidenceId } from './EvidenceId';
import type { FrameSpace } from './FrameSpace';
import type { LocationProfileContent } from './LocationProfileContent';
import type { OperationId } from './OperationId';
/**
 * Exact immutable profile document whose digest was confirmed by the user.
 */
export type ExecutableLocationProfileContent = {
    content: LocationProfileContent;
    frame_space: FrameSpace;
    setup_snapshot_evidence_id: EvidenceId;
    setup_snapshot_operation_id: OperationId;
    source_test_operation_id: OperationId;
};

