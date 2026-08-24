/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type LiveShadowConfirmationResponse = {
    confirmation_operation_id: OperationId;
    confirmed_at: UtcDateTime_Output;
    duplicate: boolean;
    preview_text: string;
    semantic_digest: string;
};

