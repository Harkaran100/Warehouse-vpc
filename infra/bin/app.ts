#!/usr/bin/env node
import { App } from "aws-cdk-lib";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";
import type { PlatformEnvironment } from "../lib/platform-observability.js";

const app = new App();
const supportedEnvironments = new Set<PlatformEnvironment>(["development", "test", "pilot"]);
const configuredEnvironment = process.env.WAREHOUSE_VPC_ENVIRONMENT ?? "development";
const configuredOperationalEmail = process.env.WAREHOUSE_VPC_OPERATIONAL_EMAIL?.trim() || undefined;
const configuredHumanApiFunctionArn = process.env.WAREHOUSE_VPC_HUMAN_API_FUNCTION_ARN?.trim() || undefined;
const configuredHumanWebAssetPath = process.env.WAREHOUSE_VPC_HUMAN_WEB_ASSET_PATH?.trim() || undefined;
const configuredTenantBootstrapFunctionArn =
  process.env.WAREHOUSE_VPC_TENANT_BOOTSTRAP_FUNCTION_ARN?.trim() || undefined;
const configuredTenantBootstrapOperatorRoleArn =
  process.env.WAREHOUSE_VPC_TENANT_BOOTSTRAP_OPERATOR_ROLE_ARN?.trim() || undefined;
if (!supportedEnvironments.has(configuredEnvironment as PlatformEnvironment)) {
  throw new Error("WAREHOUSE_VPC_ENVIRONMENT must be development, test, or pilot");
}

new Phase1FoundationStack(app, "WarehouseVpcPhase1Scaffold", {
  environmentMode: configuredEnvironment as PlatformEnvironment,
  operationalEmail: configuredOperationalEmail,
  humanApiFunctionArn: configuredHumanApiFunctionArn,
  humanWebAssetPath: configuredHumanWebAssetPath,
  tenantBootstrapFunctionArn: configuredTenantBootstrapFunctionArn,
  tenantBootstrapOperatorRoleArn: configuredTenantBootstrapOperatorRoleArn,
});
