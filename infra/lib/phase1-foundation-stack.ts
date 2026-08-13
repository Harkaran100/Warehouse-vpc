import { Stack, type StackProps } from "aws-cdk-lib";
import type { Construct } from "constructs";

/** Empty P1-002 boundary; AWS resources are introduced by their owning tickets. */
export class Phase1FoundationStack extends Stack {
  public constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
  }
}
