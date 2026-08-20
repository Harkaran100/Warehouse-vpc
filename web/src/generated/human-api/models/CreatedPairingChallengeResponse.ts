/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UtcDateTime } from './UtcDateTime';
/**
 * One-time enrollment challenge. Never cache, log, or re-render after this response.
 */
export type CreatedPairingChallengeResponse = {
    challenge: string;
    expires_at: UtcDateTime;
};

