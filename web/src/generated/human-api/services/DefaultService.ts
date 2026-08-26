/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AdministrationContextResponse } from '../models/AdministrationContextResponse';
import type { AgentInstallationSetupResponse } from '../models/AgentInstallationSetupResponse';
import type { AgentRevocationResponse } from '../models/AgentRevocationResponse';
import type { AuditRecordResponse } from '../models/AuditRecordResponse';
import type { CameraCoverageGapResponse } from '../models/CameraCoverageGapResponse';
import type { CameraCreateRequest } from '../models/CameraCreateRequest';
import type { CameraCredentialMetadata } from '../models/CameraCredentialMetadata';
import type { CameraOperationResponse } from '../models/CameraOperationResponse';
import type { CameraSetupOperationResponse } from '../models/CameraSetupOperationResponse';
import type { CameraSetupResponse } from '../models/CameraSetupResponse';
import type { ConfigurationBundleOperationsResponse } from '../models/ConfigurationBundleOperationsResponse';
import type { ConfigurationOperationsResponse } from '../models/ConfigurationOperationsResponse';
import type { ConfigurationPublishRequest } from '../models/ConfigurationPublishRequest';
import type { CreatedPairingChallengeResponse } from '../models/CreatedPairingChallengeResponse';
import type { CredentialWriteRequest } from '../models/CredentialWriteRequest';
import type { EvidencePlaybackGrantResponse } from '../models/EvidencePlaybackGrantResponse';
import type { FacilityCreateRequest } from '../models/FacilityCreateRequest';
import type { FacilityResponse } from '../models/FacilityResponse';
import type { FacilitySetupResponse } from '../models/FacilitySetupResponse';
import type { HumanSessionResponse } from '../models/HumanSessionResponse';
import type { LiveEventReviewResponse } from '../models/LiveEventReviewResponse';
import type { LiveReviewCandidateResponse } from '../models/LiveReviewCandidateResponse';
import type { LiveReviewReportResponse } from '../models/LiveReviewReportResponse';
import type { LiveReviewSubmitRequest } from '../models/LiveReviewSubmitRequest';
import type { LiveShadowConfigurationResponse } from '../models/LiveShadowConfigurationResponse';
import type { LiveShadowConfirmationResponse } from '../models/LiveShadowConfirmationResponse';
import type { LiveShadowControlRequest } from '../models/LiveShadowControlRequest';
import type { LiveShadowPreviewRequest } from '../models/LiveShadowPreviewRequest';
import type { LiveShadowPreviewResponse } from '../models/LiveShadowPreviewResponse';
import type { LiveShadowPublishRequest } from '../models/LiveShadowPublishRequest';
import type { LocationProfileCreateRequest } from '../models/LocationProfileCreateRequest';
import type { LocationProfileResponse } from '../models/LocationProfileResponse';
import type { PlatformHealthResponse } from '../models/PlatformHealthResponse';
import type { SetupSnapshotOperationRequest } from '../models/SetupSnapshotOperationRequest';
import type { SiteAgentCreateRequest } from '../models/SiteAgentCreateRequest';
import type { SiteAgentSetupResponse } from '../models/SiteAgentSetupResponse';
import type { SourceTestOperationRequest } from '../models/SourceTestOperationRequest';
import type { UtcDateTime_Input } from '../models/UtcDateTime_Input';
import type { CancelablePromise } from '../core/CancelablePromise';
import { OpenAPI } from '../core/OpenAPI';
import { request as __request } from '../core/request';
export class DefaultService {
    /**
     * Return only the signed-in human's current permitted administration scope
     * @returns AdministrationContextResponse Successful Response
     * @throws ApiError
     */
    public static getAdministrationContext(): CancelablePromise<AdministrationContextResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/administration/context',
            errors: {
                401: `Unauthorized`,
                503: `Service Unavailable`,
            },
        });
    }
    /**
     * Revoke a credential and remove its paired-agent authority
     * @returns void
     * @throws ApiError
     */
    public static revokeCameraCredential({
        facilityId,
        cameraId,
        organizationId,
    }: {
        facilityId: string,
        cameraId: string,
        organizationId: string,
    }): CancelablePromise<void> {
        return __request(OpenAPI, {
            method: 'DELETE',
            url: '/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential',
            path: {
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            query: {
                'organization_id': organizationId,
            },
            errors: {
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Create a write-only masked RTSP credential
     * @returns CameraCredentialMetadata Successful Response
     * @throws ApiError
     */
    public static createCameraCredential({
        facilityId,
        cameraId,
        requestBody,
    }: {
        facilityId: string,
        cameraId: string,
        requestBody: CredentialWriteRequest,
    }): CancelablePromise<CameraCredentialMetadata> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential',
            path: {
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Replace a write-only masked RTSP credential
     * @returns CameraCredentialMetadata Successful Response
     * @throws ApiError
     */
    public static replaceCameraCredential({
        facilityId,
        cameraId,
        requestBody,
    }: {
        facilityId: string,
        cameraId: string,
        requestBody: CredentialWriteRequest,
    }): CancelablePromise<CameraCredentialMetadata> {
        return __request(OpenAPI, {
            method: 'PUT',
            url: '/api/v1/facilities/{facility_id}/cameras/{camera_id}/credential',
            path: {
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * List facilities currently authorized for one selected organization
     * @returns FacilityResponse Successful Response
     * @throws ApiError
     */
    public static listAuthorizedFacilities({
        organizationId,
        limit = 100,
    }: {
        organizationId: string,
        limit?: number,
    }): CancelablePromise<Array<FacilityResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities',
            path: {
                'organization_id': organizationId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
                503: `Service Unavailable`,
            },
        });
    }
    /**
     * Create one facility under current organization-administrator authority
     * @returns FacilityResponse Successful Response
     * @throws ApiError
     */
    public static createFacility({
        organizationId,
        requestBody,
    }: {
        organizationId: string,
        requestBody: FacilityCreateRequest,
    }): CancelablePromise<FacilityResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities',
            path: {
                'organization_id': organizationId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
                503: `Service Unavailable`,
            },
        });
    }
    /**
     * Read one facility only after fresh current-state authorization
     * @returns FacilityResponse Successful Response
     * @throws ApiError
     */
    public static getAuthorizedFacility({
        organizationId,
        facilityId,
    }: {
        organizationId: string,
        facilityId: string,
    }): CancelablePromise<FacilityResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
                503: `Service Unavailable`,
            },
        });
    }
    /**
     * Revoke one agent installation and immediately remove cloud authority
     * @returns AgentRevocationResponse Successful Response
     * @throws ApiError
     */
    public static revokeAgentInstallation({
        organizationId,
        facilityId,
        agentInstallationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
    }): CancelablePromise<AgentRevocationResponse> {
        return __request(OpenAPI, {
            method: 'DELETE',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * List scoped explicit camera coverage gaps newest first
     * @returns CameraCoverageGapResponse Successful Response
     * @throws ApiError
     */
    public static listCameraCoverageGaps({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        limit?: number,
    }): CancelablePromise<Array<CameraCoverageGapResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/coverage-gaps',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Read scoped current camera operation state derived server-side
     * @returns CameraOperationResponse Successful Response
     * @throws ApiError
     */
    public static getCameraOperation({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
    }): CancelablePromise<CameraOperationResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/operation',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * List recent scoped bounded setup-operation receipts
     * @returns CameraSetupOperationResponse Successful Response
     * @throws ApiError
     */
    public static listCameraSetupOperations({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        limit?: number,
    }): CancelablePromise<Array<CameraSetupOperationResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Read one scoped bounded setup-operation receipt
     * @returns CameraSetupOperationResponse Successful Response
     * @throws ApiError
     */
    public static getCameraSetupOperation({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        operationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        operationId: string,
    }): CancelablePromise<CameraSetupOperationResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
                'operation_id': operationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Cancel one unexecuted bounded setup operation
     * @returns CameraSetupOperationResponse Successful Response
     * @throws ApiError
     */
    public static cancelCameraSetupOperation({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        operationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        operationId: string,
    }): CancelablePromise<CameraSetupOperationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/cancel',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
                'operation_id': operationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Create an audited exact-version grant for one verified setup snapshot
     * @returns EvidencePlaybackGrantResponse Successful Response
     * @throws ApiError
     */
    public static createCameraSetupSnapshotPlaybackGrant({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        operationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        operationId: string,
    }): CancelablePromise<EvidencePlaybackGrantResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup-operations/{operation_id}/snapshot-playback-grant',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
                'operation_id': operationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Request exactly one snapshot after a fresh successful source test
     * @returns CameraSetupOperationResponse Successful Response
     * @throws ApiError
     */
    public static requestCameraSetupSnapshot({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        requestBody: SetupSnapshotOperationRequest,
    }): CancelablePromise<CameraSetupOperationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/snapshot',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Request one bounded edge-polled camera source test
     * @returns CameraSetupOperationResponse Successful Response
     * @throws ApiError
     */
    public static requestCameraSourceTest({
        organizationId,
        facilityId,
        agentInstallationId,
        cameraId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        cameraId: string,
        requestBody: SourceTestOperationRequest,
    }): CancelablePromise<CameraSetupOperationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/cameras/{camera_id}/setup/source-test',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'camera_id': cameraId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Read truthful selected, applied, rejected, and stale non-live configuration state
     * @returns ConfigurationOperationsResponse Successful Response
     * @throws ApiError
     */
    public static getAgentConfigurationOperations({
        organizationId,
        facilityId,
        agentInstallationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
    }): CancelablePromise<ConfigurationOperationsResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Publish one immutable Phase 1 non-live configuration bundle
     * @returns ConfigurationBundleOperationsResponse Successful Response
     * @throws ApiError
     */
    public static publishAgentConfiguration({
        organizationId,
        facilityId,
        agentInstallationId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        requestBody: ConfigurationPublishRequest,
    }): CancelablePromise<ConfigurationBundleOperationsResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Select one older previously applied immutable configuration bundle
     * @returns ConfigurationBundleOperationsResponse Successful Response
     * @throws ApiError
     */
    public static rollbackAgentConfiguration({
        organizationId,
        facilityId,
        agentInstallationId,
        configurationBundleId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        configurationBundleId: string,
    }): CancelablePromise<ConfigurationBundleOperationsResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/configuration/{configuration_bundle_id}/rollback',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
                'configuration_bundle_id': configurationBundleId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Explicitly confirm one pending installation pairing
     * @returns AgentInstallationSetupResponse Successful Response
     * @throws ApiError
     */
    public static confirmAgentPairing({
        organizationId,
        facilityId,
        agentInstallationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
    }): CancelablePromise<AgentInstallationSetupResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/confirm',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * List immutable live-shadow configuration history newest first
     * @returns LiveShadowConfigurationResponse Successful Response
     * @throws ApiError
     */
    public static listLiveShadowConfigurations({
        organizationId,
        facilityId,
        agentInstallationId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        limit?: number,
    }): CancelablePromise<Array<LiveShadowConfigurationResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/configurations',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Publish one confirmed immutable live configuration in PAUSED state
     * @returns LiveShadowConfigurationResponse Successful Response
     * @throws ApiError
     */
    public static publishLiveShadowConfiguration({
        organizationId,
        facilityId,
        agentInstallationId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        requestBody: LiveShadowPublishRequest,
    }): CancelablePromise<LiveShadowConfigurationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/configurations',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Request one audited SHADOW start or PAUSED transition for the selected live configuration
     * @returns LiveShadowConfigurationResponse Successful Response
     * @throws ApiError
     */
    public static requestLiveShadowControl({
        organizationId,
        facilityId,
        agentInstallationId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
        requestBody: LiveShadowControlRequest,
    }): CancelablePromise<LiveShadowConfigurationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agent-installations/{agent_installation_id}/live-shadow/control',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * List current authorized agent/platform health for one facility
     * @returns PlatformHealthResponse Successful Response
     * @throws ApiError
     */
    public static listFacilityPlatformHealth({
        organizationId,
        facilityId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        limit?: number,
    }): CancelablePromise<Array<PlatformHealthResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/health',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Get current authorized platform health for one agent
     * @returns PlatformHealthResponse Successful Response
     * @throws ApiError
     */
    public static getAgentPlatformHealth({
        organizationId,
        facilityId,
        agentInstallationId,
    }: {
        organizationId: string,
        facilityId: string,
        agentInstallationId: string,
    }): CancelablePromise<PlatformHealthResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/agents/{agent_installation_id}/health',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'agent_installation_id': agentInstallationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * List bounded, facility-scoped, secret-safe audit history
     * @returns AuditRecordResponse Successful Response
     * @throws ApiError
     */
    public static listFacilityAudit({
        organizationId,
        facilityId,
        limit = 100,
        beforeOccurredAt,
        beforeOperationId,
    }: {
        organizationId: string,
        facilityId: string,
        limit?: number,
        beforeOccurredAt?: (UtcDateTime_Input | null),
        beforeOperationId?: (string | null),
    }): CancelablePromise<Array<AuditRecordResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/audit',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            query: {
                'limit': limit,
                'before_occurred_at': beforeOccurredAt,
                'before_operation_id': beforeOperationId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Register one camera's non-secret facility metadata
     * @returns CameraSetupResponse Successful Response
     * @throws ApiError
     */
    public static createCamera({
        organizationId,
        facilityId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        requestBody: CameraCreateRequest,
    }): CancelablePromise<CameraSetupResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * List only verified scoped live candidates eligible for human review
     * @returns LiveReviewCandidateResponse Successful Response
     * @throws ApiError
     */
    public static listLiveReviewCandidates({
        organizationId,
        facilityId,
        cameraId,
        procedureId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        procedureId: string,
        limit?: number,
    }): CancelablePromise<Array<LiveReviewCandidateResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            query: {
                'procedure_id': procedureId,
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Create an audited exact-version playback grant for one eligible live candidate
     * @returns EvidencePlaybackGrantResponse Successful Response
     * @throws ApiError
     */
    public static createLiveReviewPlaybackGrant({
        organizationId,
        facilityId,
        cameraId,
        eventId,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        eventId: string,
    }): CancelablePromise<EvidencePlaybackGrantResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/playback-grant',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
                'event_id': eventId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Append one idempotent two-step judgement to a verified scoped live candidate
     * @returns LiveEventReviewResponse Successful Response
     * @throws ApiError
     */
    public static submitLiveEventReview({
        organizationId,
        facilityId,
        cameraId,
        eventId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        eventId: string,
        requestBody: LiveReviewSubmitRequest,
    }): CancelablePromise<LiveEventReviewResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-candidates/{event_id}/reviews',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
                'event_id': eventId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Read a bounded one-camera shadow review report without performance claims
     * @returns LiveReviewReportResponse Successful Response
     * @throws ApiError
     */
    public static getLiveReviewReport({
        organizationId,
        facilityId,
        cameraId,
        procedureId,
        gapLimit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        procedureId: string,
        gapLimit?: number,
    }): CancelablePromise<LiveReviewReportResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-review-report',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            query: {
                'procedure_id': procedureId,
                'gap_limit': gapLimit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * List immutable scoped live-event review results newest first
     * @returns LiveEventReviewResponse Successful Response
     * @throws ApiError
     */
    public static listLiveEventReviews({
        organizationId,
        facilityId,
        cameraId,
        procedureId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        procedureId: string,
        limit?: number,
    }): CancelablePromise<Array<LiveEventReviewResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/live-reviews',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            query: {
                'procedure_id': procedureId,
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * List immutable camera location-profile revisions newest first
     * @returns LocationProfileResponse Successful Response
     * @throws ApiError
     */
    public static listCameraLocationProfiles({
        organizationId,
        facilityId,
        cameraId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        limit?: number,
    }): CancelablePromise<Array<LocationProfileResponse>> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Create one immutable profile revision from verified setup provenance
     * @returns LocationProfileResponse Successful Response
     * @throws ApiError
     */
    public static createCameraLocationProfile({
        organizationId,
        facilityId,
        cameraId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        requestBody: LocationProfileCreateRequest,
    }): CancelablePromise<LocationProfileResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Read one scoped immutable camera location-profile revision
     * @returns LocationProfileResponse Successful Response
     * @throws ApiError
     */
    public static getCameraLocationProfileVersion({
        organizationId,
        facilityId,
        cameraId,
        locationProfileId,
        version,
    }: {
        organizationId: string,
        facilityId: string,
        cameraId: string,
        locationProfileId: string,
        version: number,
    }): CancelablePromise<LocationProfileResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/cameras/{camera_id}/location-profiles/{location_profile_id}/versions/{version}',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'camera_id': cameraId,
                'location_profile_id': locationProfileId,
                'version': version,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                404: `Not Found`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Explicitly confirm one exact W-SAF-004 semantic configuration
     * @returns LiveShadowConfirmationResponse Successful Response
     * @throws ApiError
     */
    public static confirmLiveShadowConfiguration({
        organizationId,
        facilityId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        requestBody: LiveShadowPreviewRequest,
    }): CancelablePromise<LiveShadowConfirmationResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/confirmations',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Render the exact W-SAF-004 shadow preview before confirmation
     * @returns LiveShadowPreviewResponse Successful Response
     * @throws ApiError
     */
    public static previewLiveShadowConfiguration({
        organizationId,
        facilityId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        requestBody: LiveShadowPreviewRequest,
    }): CancelablePromise<LiveShadowPreviewResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/live-shadow/preview',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Read current authorized agent, pairing, camera, and safe credential setup
     * @returns FacilitySetupResponse Successful Response
     * @throws ApiError
     */
    public static getFacilitySetup({
        organizationId,
        facilityId,
        limit = 100,
    }: {
        organizationId: string,
        facilityId: string,
        limit?: number,
    }): CancelablePromise<FacilitySetupResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/setup',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Validation Error`,
            },
        });
    }
    /**
     * Create one logical site agent within the authorized facility
     * @returns SiteAgentSetupResponse Successful Response
     * @throws ApiError
     */
    public static createSiteAgent({
        organizationId,
        facilityId,
        requestBody,
    }: {
        organizationId: string,
        facilityId: string,
        requestBody: SiteAgentCreateRequest,
    }): CancelablePromise<SiteAgentSetupResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Create one short-lived, single-use enrollment challenge
     * @returns CreatedPairingChallengeResponse Successful Response
     * @throws ApiError
     */
    public static createPairingChallenge({
        organizationId,
        facilityId,
        siteAgentId,
    }: {
        organizationId: string,
        facilityId: string,
        siteAgentId: string,
    }): CancelablePromise<CreatedPairingChallengeResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/v1/organizations/{organization_id}/facilities/{facility_id}/site-agents/{site_agent_id}/pairing-challenges',
            path: {
                'organization_id': organizationId,
                'facility_id': facilityId,
                'site_agent_id': siteAgentId,
            },
            errors: {
                401: `Unauthorized`,
                403: `Forbidden`,
                422: `Unprocessable Entity`,
            },
        });
    }
    /**
     * Return the authenticated internal user session
     * @returns HumanSessionResponse Successful Response
     * @throws ApiError
     */
    public static getAuthenticatedSession(): CancelablePromise<HumanSessionResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/v1/session',
            errors: {
                401: `Invalid or absent session`,
                500: `Internal service failure`,
                503: `Authentication unavailable`,
            },
        });
    }
}
