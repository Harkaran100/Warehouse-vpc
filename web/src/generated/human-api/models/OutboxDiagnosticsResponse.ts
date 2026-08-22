/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type OutboxDiagnosticsResponse = {
    last_successful_control_contact_at: (UtcDateTime_Output | null);
    last_successful_sync_at: (UtcDateTime_Output | null);
    oldest_age_seconds: (number | null);
    pending_count: (number | null);
    quarantine_count: (number | null);
};

