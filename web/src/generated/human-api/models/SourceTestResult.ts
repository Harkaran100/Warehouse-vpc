/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CameraScope } from './CameraScope';
import type { OperationId } from './OperationId';
import type { SafeContractError } from './SafeContractError';
import type { SafeDiagnostic } from './SafeDiagnostic';
import type { SetupOperationTerminalState } from './SetupOperationTerminalState';
import type { SourceTestFacts } from './SourceTestFacts';
import type { UtcDateTime_Output } from './UtcDateTime_Output';
/**
 * A terminal source-test receipt with bounded freshness and diagnostics.
 */
export type SourceTestResult = {
    diagnostics?: Array<SafeDiagnostic>;
    error?: (SafeContractError | null);
    facts?: (SourceTestFacts | null);
    fresh_until: UtcDateTime_Output;
    observed_at: UtcDateTime_Output;
    operation_id: OperationId;
    request_kind?: string;
    scope: CameraScope;
    terminal_state: SetupOperationTerminalState;
};

