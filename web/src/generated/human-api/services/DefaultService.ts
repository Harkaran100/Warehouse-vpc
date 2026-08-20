/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AdministrationContextResponse } from '../models/AdministrationContextResponse';
import type { CameraCredentialMetadata } from '../models/CameraCredentialMetadata';
import type { CredentialWriteRequest } from '../models/CredentialWriteRequest';
import type { FacilityCreateRequest } from '../models/FacilityCreateRequest';
import type { FacilityResponse } from '../models/FacilityResponse';
import type { HumanSessionResponse } from '../models/HumanSessionResponse';
import type { PlatformHealthResponse } from '../models/PlatformHealthResponse';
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
