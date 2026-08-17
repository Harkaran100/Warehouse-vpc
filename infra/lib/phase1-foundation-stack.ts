import { Stack, type StackProps } from "aws-cdk-lib";
import type { Construct } from "constructs";

import { EvidenceStorage } from "./evidence-storage.js";
import { HumanIdentity } from "./human-identity.js";
import { AgentRequestTransport } from "./agent-request-transport.js";
import {
  PlatformObservability,
  type PlatformEnvironment,
} from "./platform-observability.js";

export interface Phase1FoundationStackProps extends StackProps {
  readonly environmentMode?: PlatformEnvironment;
  readonly operationalEmail?: string;
  /** ARN of the deployment-packaged P1-021 Python ingress Lambda. */
  readonly agentRequestIngressFunctionArn?: string;
}

/** Phase 1 foundation composed from ticket-owned infrastructure constructs. */
export class Phase1FoundationStack extends Stack {
  public readonly evidenceStorage: EvidenceStorage;

  public constructor(scope: Construct, id: string, props: Phase1FoundationStackProps = {}) {
    super(scope, id, props);

    const environment = props.environmentMode ?? "development";
    new PlatformObservability(this, "Observability", {
      environment,
      operationalEmail: props.operationalEmail,
    });
    new HumanIdentity(this, "HumanIdentity", { environment });
    this.evidenceStorage = new EvidenceStorage(this, "EvidenceStorage", { environment });
    if (props.agentRequestIngressFunctionArn !== undefined) {
      new AgentRequestTransport(this, "AgentRequestTransport", {
        ingressFunctionArn: props.agentRequestIngressFunctionArn,
      });
    }
  }
}
