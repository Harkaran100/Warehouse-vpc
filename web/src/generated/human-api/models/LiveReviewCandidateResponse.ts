/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AgentInstallationId } from './AgentInstallationId';
import type { CameraId } from './CameraId';
import type { ConfigurationBundleId } from './ConfigurationBundleId';
import type { EventId } from './EventId';
import type { EvidenceId } from './EvidenceId';
import type { OperationId } from './OperationId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type LiveReviewCandidateResponse = {
    agent_installation_id: AgentInstallationId;
    camera_id: CameraId;
    configuration_bundle_id: ConfigurationBundleId;
    configuration_content_digest: string;
    confirmation_operation_id: OperationId;
    entity_category: string;
    event_id: EventId;
    evidence_id: EvidenceId;
    evidence_state: string;
    location_profile_id: string;
    location_profile_version: number;
    occurred_at: UtcDateTime_Output;
    procedure_id: string;
    procedure_version: number;
    reviewed: boolean;
    rule_text: string;
    severity: string;
    stream_session_id: string;
    template_id: string;
    zone_id: string;
};

