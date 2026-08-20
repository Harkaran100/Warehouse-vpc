/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraCredentialMetadata } from './CameraCredentialMetadata';
import type { CameraId } from './CameraId';
export type CameraSetupResponse = {
    camera_id: CameraId;
    credential: (CameraCredentialMetadata | null);
    display_name: string;
    frame_height: (number | null);
    frame_width: (number | null);
    status: string;
    time_zone: string;
};

