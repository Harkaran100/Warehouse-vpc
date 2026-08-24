/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BoundedIdentifier } from './BoundedIdentifier';
import type { BoundedVersion } from './BoundedVersion';
import type { CameraId } from './CameraId';
import type { FrameSpace } from './FrameSpace';
import type { Sha256Digest } from './Sha256Digest';
/**
 * The immutable profile revision and canonical content selected for a camera.
 */
export type LocationProfileReference = {
    camera_id: CameraId;
    content_hash: Sha256Digest;
    frame_space: FrameSpace;
    location_profile_id: BoundedIdentifier;
    version: BoundedVersion;
};

