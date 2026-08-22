/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AgentInstallationId } from './AgentInstallationId';
import type { SiteAgentId } from './SiteAgentId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
export type PairingChallengeStatusResponse = {
    agent_installation_id: (AgentInstallationId | null);
    confirmation_expires_at: (UtcDateTime_Output | null);
    expires_at: UtcDateTime_Output;
    site_agent_id: SiteAgentId;
    status: string;
};

