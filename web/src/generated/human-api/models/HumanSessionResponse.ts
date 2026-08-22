/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { UserId } from './UserId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * Authenticated identity metadata; never authority or bearer-token material.
 */
export type HumanSessionResponse = {
    authenticated_at: UtcDateTime_Output;
    expires_at: UtcDateTime_Output;
    issued_at: UtcDateTime_Output;
    user_id: UserId;
};

