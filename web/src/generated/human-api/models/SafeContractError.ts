/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CorrelationId } from './CorrelationId';
import type { ErrorCode } from './ErrorCode';
import type { FieldIssue } from './FieldIssue';
import type { RetryDisposition } from './RetryDisposition';
/**
 * Public error whose message and retry behavior are fixed by its code.
 */
export type SafeContractError = {
    code: ErrorCode;
    correlation_id: CorrelationId;
    issues?: Array<FieldIssue>;
    message: string;
    retry_disposition: RetryDisposition;
};

