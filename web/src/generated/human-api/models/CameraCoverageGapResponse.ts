/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { CoverageGap } from './CoverageGap';
import type { OperationId } from './OperationId';
/**
 * A scoped, secret-free coverage-gap projection.
 */
export type CameraCoverageGapResponse = {
    duplicate: boolean;
    gap: CoverageGap;
    gap_operation_id: OperationId;
};

