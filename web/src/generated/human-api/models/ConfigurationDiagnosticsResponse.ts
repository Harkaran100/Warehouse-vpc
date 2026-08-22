/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type ConfigurationDiagnosticsResponse = {
    acknowledged_at: (UtcDateTime_Output | null);
    acknowledged_bundle_id: (string | null);
    acknowledged_content_digest: (string | null);
    acknowledgement_error_code: (string | null);
    acknowledgement_result: (string | null);
    reported_bundle_id: (string | null);
    reported_content_digest: (string | null);
    reported_status: (string | null);
    selected_at: (UtcDateTime_Output | null);
    selected_bundle_id: (string | null);
    selected_content_digest: (string | null);
    selected_version: (number | null);
    selection_reason: (string | null);
};

