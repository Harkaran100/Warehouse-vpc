/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type AuditRecordResponse = {
    action: string;
    actor_user_id: string;
    occurred_at: UtcDateTime_Output;
    operation_id: string;
    payload: Record<string, any>;
    resource_id: string;
    resource_type: string;
    result: string;
};

