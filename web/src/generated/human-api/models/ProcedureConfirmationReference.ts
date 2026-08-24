/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OperationId } from './OperationId';
import type { Sha256Digest } from './Sha256Digest';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * An audited confirmation reference bound to one exact semantic identity.
 */
export type ProcedureConfirmationReference = {
    confirmation_operation_id: OperationId;
    confirmed_at: UtcDateTime_Output;
    semantic_digest: Sha256Digest;
};

