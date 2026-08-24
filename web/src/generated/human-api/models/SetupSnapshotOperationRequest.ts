/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OperationId } from './OperationId';
/**
 * One snapshot only after the named source-test receipt succeeded.
 */
export type SetupSnapshotOperationRequest = {
    operation_id: OperationId;
    successful_source_test_operation_id: OperationId;
};

