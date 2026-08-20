import { aws_lambda as lambda } from "aws-cdk-lib";
import { Construct } from "constructs";

export interface TenantBootstrapDeliveryProps {
  /** Deployment-packaged direct-invocation Lambda running P1-036a's handler. */
  readonly functionArn: string;
  /** Exact internal operations principal permitted to invoke that Lambda. */
  readonly operatorRoleArn: string;
}

/**
 * IAM-only entry point for controlled first-tenant provisioning.
 *
 * No API Gateway, Cognito user-pool group, browser route, or tenant-scoped
 * policy can reach this Lambda. The supplied deployment/operations role is
 * the only caller added by this construct; deployment validation also rejects
 * broader permissions on the imported function or account IAM policies.
 */
export class TenantBootstrapDelivery extends Construct {
  public constructor(scope: Construct, id: string, props: TenantBootstrapDeliveryProps) {
    super(scope, id);

    new lambda.CfnPermission(this, "AllowOnlyConfiguredOperator", {
      action: "lambda:InvokeFunction",
      functionName: props.functionArn,
      principal: props.operatorRoleArn,
    });
  }
}
