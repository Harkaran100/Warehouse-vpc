/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { LocationProfileContent } from './LocationProfileContent';
import type { OperationId } from './OperationId';
/**
 * Create one immutable camera location-profile revision.
 */
export type LocationProfileCreateRequest = {
    content: LocationProfileContent;
    setup_snapshot_operation_id: OperationId;
    source_test_operation_id: OperationId;
};

