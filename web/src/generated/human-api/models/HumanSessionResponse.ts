/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UserId } from './UserId';
import type { UtcDateTime } from './UtcDateTime';
/**
 * Authenticated identity metadata; never authority or bearer-token material.
 */
export type HumanSessionResponse = {
    authenticated_at: UtcDateTime;
    expires_at: UtcDateTime;
    issued_at: UtcDateTime;
    user_id: UserId;
};

