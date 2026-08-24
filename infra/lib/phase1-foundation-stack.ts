import { Stack, Tags, type StackProps } from "aws-cdk-lib";
import type { Construct } from "constructs";

import { EvidenceStorage } from "./evidence-storage.js";
import { HumanIdentity } from "./human-identity.js";
import { AgentRequestTransport } from "./agent-request-transport.js";
import { HumanAdministrationDelivery } from "./human-administration-delivery.js";
import { TenantBootstrapDelivery } from "./tenant-bootstrap-delivery.js";
import {
  PlatformObservability,
  type PlatformEnvironment,
} from "./platform-observability.js";

export interface Phase1FoundationStackProps extends StackProps {
  readonly environmentMode?: PlatformEnvironment;
  readonly operationalEmail?: string;
  /** ARN of the deployment-packaged P1-021 Python ingress Lambda. */
  readonly agentRequestIngressFunctionArn?: string;
  /** ARN of the deployment-packaged human HTTP Lambda. */
  readonly humanApiFunctionArn?: string;
  /** Prebuilt static Next export supplied by the deployment pipeline. */
  readonly humanWebAssetPath?: string;
  /** ARN of the deployment-packaged P1-036a direct-invocation Lambda. */
  readonly tenantBootstrapFunctionArn?: string;
  /** IAM role ARN of the narrowly approved deployment/operations caller. */
  readonly tenantBootstrapOperatorRoleArn?: string;
}

/** Phase 1 foundation composed from ticket-owned infrastructure constructs. */
export class Phase1FoundationStack extends Stack {
  public readonly evidenceStorage: EvidenceStorage;

  public constructor(scope: Construct, id: string, props: Phase1FoundationStackProps = {}) {
    super(scope, id, props);

    const environment = props.environmentMode ?? "development";
    // These stable, non-sensitive tags let the controlled Phase 2 development
    // account attribute resources without committing an account ID or a human
    // operator identity. The private account-control record names the current
    // accountable operator.
    Tags.of(this).add("warehouse-vpc:environment", environment);
    Tags.of(this).add("warehouse-vpc:owner", "warehouse-vpc");
    Tags.of(this).add("warehouse-vpc:phase", "phase-2");
    new PlatformObservability(this, "Observability", {
      environment,
      operationalEmail: props.operationalEmail,
    });
    const humanIdentity = new HumanIdentity(this, "HumanIdentity", { environment });
    this.evidenceStorage = new EvidenceStorage(this, "EvidenceStorage", { environment });
    if (props.agentRequestIngressFunctionArn !== undefined) {
      new AgentRequestTransport(this, "AgentRequestTransport", {
        ingressFunctionArn: props.agentRequestIngressFunctionArn,
      });
    }
    if (
      (props.humanApiFunctionArn === undefined) !== (props.humanWebAssetPath === undefined)
    ) {
      throw new Error(
        "humanApiFunctionArn and humanWebAssetPath must be configured together for administration delivery",
      );
    }
    if (props.humanApiFunctionArn !== undefined && props.humanWebAssetPath !== undefined) {
      new HumanAdministrationDelivery(this, "HumanAdministrationDelivery", {
        environment,
        humanApiFunctionArn: props.humanApiFunctionArn,
        identity: humanIdentity,
        webAssetPath: props.humanWebAssetPath,
      });
    }
    if (
      (props.tenantBootstrapFunctionArn === undefined) !==
      (props.tenantBootstrapOperatorRoleArn === undefined)
    ) {
      throw new Error(
        "tenantBootstrapFunctionArn and tenantBootstrapOperatorRoleArn must be configured together",
      );
    }
    if (
      props.tenantBootstrapFunctionArn !== undefined &&
      props.tenantBootstrapOperatorRoleArn !== undefined
    ) {
      new TenantBootstrapDelivery(this, "TenantBootstrapDelivery", {
        functionArn: props.tenantBootstrapFunctionArn,
        operatorRoleArn: props.tenantBootstrapOperatorRoleArn,
      });
    }
  }
}
