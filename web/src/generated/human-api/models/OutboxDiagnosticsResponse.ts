/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UtcDateTime } from './UtcDateTime';
export type OutboxDiagnosticsResponse = {
    last_successful_control_contact_at: (UtcDateTime | null);
    last_successful_sync_at: (UtcDateTime | null);
    oldest_age_seconds: (number | null);
    pending_count: (number | null);
    quarantine_count: (number | null);
};

