import { Stack, type StackProps } from "aws-cdk-lib";
import type { Construct } from "constructs";

import {
  PlatformObservability,
  type PlatformEnvironment,
} from "./platform-observability.js";

export interface Phase1FoundationStackProps extends StackProps {
  readonly environmentMode?: PlatformEnvironment;
  readonly operationalEmail?: string;
}

/** Phase 1 foundation composed from ticket-owned infrastructure constructs. */
export class Phase1FoundationStack extends Stack {
  public constructor(scope: Construct, id: string, props: Phase1FoundationStackProps = {}) {
    super(scope, id, props);

    new PlatformObservability(this, "Observability", {
      environment: props.environmentMode ?? "development",
      operationalEmail: props.operationalEmail,
    });
  }
}
