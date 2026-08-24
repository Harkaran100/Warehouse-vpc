/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { EventId } from './EventId';
import type { EvidenceId } from './EvidenceId';
import type { IncorrectCause } from './IncorrectCause';
import type { OperationId } from './OperationId';
import type { PrimaryLabel } from './PrimaryLabel';
import type { UserId } from './UserId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type LiveEventReviewResponse = {
    duplicate: boolean;
    event_id: EventId;
    evidence_id: EvidenceId;
    incorrect_cause: (IncorrectCause | null);
    note: (string | null);
    primary_label: PrimaryLabel;
    review_operation_id: OperationId;
    reviewed_at: UtcDateTime_Output;
    reviewer_user_id: UserId;
};

