/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraId } from './CameraId';
import type { LiveReviewCoverageGapResponse } from './LiveReviewCoverageGapResponse';
import type { LiveReviewEvidenceFailureResponse } from './LiveReviewEvidenceFailureResponse';
export type LiveReviewReportResponse = {
    awaiting_evidence_count: number;
    camera_id: CameraId;
    candidate_count: number;
    coverage_gaps: Array<LiveReviewCoverageGapResponse>;
    failed_evidence_count: number;
    failed_evidence_reasons: Array<LiveReviewEvidenceFailureResponse>;
    interpretation: string;
    procedure_id: string;
    reviewed_count: number;
    unreviewed_count: number;
    verified_evidence_count: number;
};

