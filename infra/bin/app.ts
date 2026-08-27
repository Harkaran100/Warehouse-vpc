#!/usr/bin/env node
import { App } from "aws-cdk-lib";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";
import { Phase2DeploymentBootstrapStack } from "../lib/phase2-deployment-bootstrap-stack.js";
import { Phase2DeploymentStack } from "../lib/phase2-deployment-stack.js";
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

new Phase2DeploymentBootstrapStack(app, "WarehouseVpcPhase2DeploymentBootstrap");

// Safe placeholders keep ordinary local synthesis credential-free. The guarded
// P2-026 packaging command supplies exact versioned artifact values; deployment
// tooling rejects these placeholders before it can contact AWS.
const artifactCommit = process.env.WAREHOUSE_VPC_ARTIFACT_COMMIT ?? "0000000000000000000000000000000000000000";
new Phase2DeploymentStack(app, "WarehouseVpcPhase2Development", {
  administrationDomainName:
    process.env.WAREHOUSE_VPC_ADMINISTRATION_DOMAIN ?? "admin.local.invalid",
  agentDomainName:
    process.env.WAREHOUSE_VPC_AGENT_DOMAIN ?? "agent.local.invalid",
  agentTruststoreKey:
    process.env.WAREHOUSE_VPC_AGENT_TRUSTSTORE_KEY ?? `phase2/${artifactCommit}/truststore.pem`,
  agentTruststoreVersion:
    process.env.WAREHOUSE_VPC_AGENT_TRUSTSTORE_VERSION ?? "local-synth-placeholder",
  artifactBucketName:
    process.env.WAREHOUSE_VPC_ARTIFACT_BUCKET ?? "warehouse-vpc-local-synth-placeholder",
  artifactCommit,
  applicationArtifactKey:
    process.env.WAREHOUSE_VPC_APPLICATION_ARTIFACT_KEY ?? `phase2/${artifactCommit}/application.zip`,
  applicationArtifactVersion:
    process.env.WAREHOUSE_VPC_APPLICATION_ARTIFACT_VERSION ?? "local-synth-placeholder",
  certificateArn:
    process.env.WAREHOUSE_VPC_CERTIFICATE_ARN ??
    "arn:aws:acm:us-east-1:111111111111:certificate/00000000-0000-4000-8000-000000000000",
  deploymentBoundaryArn:
    process.env.WAREHOUSE_VPC_DEPLOYMENT_BOUNDARY_ARN ??
    "arn:aws:iam::111111111111:policy/warehouse-vpc-development-boundary",
  hostedZoneId: process.env.WAREHOUSE_VPC_HOSTED_ZONE_ID ?? "Z0000000000000000000",
  hostedZoneName: process.env.WAREHOUSE_VPC_HOSTED_ZONE_NAME ?? "local.invalid",
  iotDataEndpoint:
    process.env.WAREHOUSE_VPC_IOT_DATA_ENDPOINT ??
    "local-ats.iot.us-east-1.amazonaws.com",
});
