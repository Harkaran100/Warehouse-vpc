/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ConfigurationBundleOperationsResponse } from './ConfigurationBundleOperationsResponse';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type ConfigurationOperationsResponse = {
    acknowledgement_received_at: (UtcDateTime_Output | null);
    agent_installation_id: string;
    application_status: (string | null);
    bundles: Array<ConfigurationBundleOperationsResponse>;
    delivery_status: (string | null);
    latest_stale_acknowledgement_received_at: (UtcDateTime_Output | null);
    selected_bundle_id: (string | null);
    site_agent_id: string;
    stale_acknowledgement_count: number;
};

