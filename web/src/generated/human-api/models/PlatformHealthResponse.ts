/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ConfigurationDiagnosticsResponse } from './ConfigurationDiagnosticsResponse';
import type { FacilityId } from './FacilityId';
import type { OrganizationId } from './OrganizationId';
import type { OutboxDiagnosticsResponse } from './OutboxDiagnosticsResponse';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Current agent/platform health only; this is not camera-stream health.
 */
export type PlatformHealthResponse = {
    accelerator: (Record<string, any> | null);
    agent_installation_id: string;
    clock_offset_milliseconds: (number | null);
    configuration: ConfigurationDiagnosticsResponse;
    disk_free_bytes: (number | null);
    disk_total_bytes: (number | null);
    facility_id: FacilityId;
    health_state: string;
    issue_codes: Array<string>;
    last_observation_id: (string | null);
    last_observation_sequence: (number | null);
    last_observed_at: (UtcDateTime_Output | null);
    last_received_at: (UtcDateTime_Output | null);
    organization_id: OrganizationId;
    outbox: OutboxDiagnosticsResponse;
    pairing_state: string;
    process_state: (string | null);
    site_agent_id: string;
};

