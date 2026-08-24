/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraId } from './CameraId';
import type { EvidenceId } from './EvidenceId';
import type { LocationProfileContent } from './LocationProfileContent';
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Historical, media-free projection of one immutable profile revision.
 */
export type LocationProfileResponse = {
    camera_id: CameraId;
    content: LocationProfileContent;
    content_digest: string;
    created_at: UtcDateTime_Output;
    frame_height: number;
    frame_width: number;
    location_profile_id: string;
    setup_snapshot_evidence_id: EvidenceId;
    setup_snapshot_operation_id: OperationId;
    source_test_operation_id: OperationId;
    version: number;
};

