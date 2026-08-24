/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { IncorrectCause } from './IncorrectCause';
import type { OperationId } from './OperationId';
import type { PrimaryLabel } from './PrimaryLabel';
/**
 * Bounded two-step review input; reviewer and scope are server-derived.
 */
export type LiveReviewSubmitRequest = {
    incorrect_cause?: (IncorrectCause | null);
    note?: (string | null);
    primary_label: PrimaryLabel;
    review_operation_id: OperationId;
};

