/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AgentInstallationSetupResponse } from './AgentInstallationSetupResponse';
import type { CameraSetupResponse } from './CameraSetupResponse';
import type { PairingChallengeStatusResponse } from './PairingChallengeStatusResponse';
import type { SiteAgentSetupResponse } from './SiteAgentSetupResponse';
export type FacilitySetupResponse = {
    cameras: Array<CameraSetupResponse>;
    installations: Array<AgentInstallationSetupResponse>;
    pairing_challenges: Array<PairingChallengeStatusResponse>;
    site_agents: Array<SiteAgentSetupResponse>;
};

