/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { EvidenceId } from './EvidenceId';
import type { OperationId } from './OperationId';
import type { SafeContractError } from './SafeContractError';
import type { SafeDiagnostic } from './SafeDiagnostic';
import type { SetupOperationTerminalState } from './SetupOperationTerminalState';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * A terminal snapshot receipt referring only to verified evidence identity.
 */
export type SetupSnapshotResult = {
    diagnostics?: Array<SafeDiagnostic>;
    error?: (SafeContractError | null);
    evidence_id?: (EvidenceId | null);
    fresh_until: UtcDateTime_Output;
    observed_at: UtcDateTime_Output;
    operation_id: OperationId;
    request_kind?: string;
    scope: CameraScope;
    terminal_state: SetupOperationTerminalState;
};

