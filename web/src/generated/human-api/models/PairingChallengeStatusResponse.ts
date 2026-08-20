/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AgentInstallationId } from './AgentInstallationId';
import type { SiteAgentId } from './SiteAgentId';
import type { UtcDateTime } from './UtcDateTime';
export type PairingChallengeStatusResponse = {
    agent_installation_id: (AgentInstallationId | null);
    confirmation_expires_at: (UtcDateTime | null);
    expires_at: UtcDateTime;
    site_agent_id: SiteAgentId;
    status: string;
};

