/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { EvidenceId } from './EvidenceId';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * One short-lived exact-version GET grant; no storage key is exposed.
 */
export type EvidencePlaybackGrantResponse = {
    evidence_id: EvidenceId;
    expires_at: UtcDateTime_Output;
    operation: string;
    required_headers: Record<string, string>;
    url: string;
};

