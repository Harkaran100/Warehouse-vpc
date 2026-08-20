import {
  Duration,
  RemovalPolicy,
  aws_cognito as cognito,
} from "aws-cdk-lib";
import { Construct } from "constructs";

import type { PlatformEnvironment } from "./platform-observability.js";

export interface HumanIdentityProps {
  readonly environment: PlatformEnvironment;
}

/** Invite-only Cognito identity boundary; PostgreSQL remains authoritative for access. */
export class HumanIdentity extends Construct {
  public readonly userPool: cognito.UserPool;
  public readonly userPoolClient: cognito.UserPoolClient;

  public constructor(scope: Construct, id: string, props: HumanIdentityProps) {
    super(scope, id);

    const isPilot = props.environment === "pilot";
    this.userPool = new cognito.UserPool(this, "UserPool", {
      userPoolName: `warehouse-vpc-${props.environment}-humans`,
      selfSignUpEnabled: false,
      signInAliases: { email: true },
      autoVerify: { email: true },
      accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
      mfa: cognito.Mfa.OFF,
      passwordPolicy: {
        minLength: 16,
        requireDigits: true,
        requireLowercase: true,
        requireSymbols: true,
        requireUppercase: true,
        tempPasswordValidity: Duration.days(7),
      },
      standardAttributes: {
        email: { required: true, mutable: true },
      },
      // P1-036a's internal workflow uses this opaque, immutable marker only
      // to recover a Cognito account after a provider/database interruption.
      // It is not tenant authority and is never supplied by the browser.
      customAttributes: {
        tenant_bootstrap_operation_id: new cognito.StringAttribute({
          mutable: false,
          minLen: 35,
          maxLen: 35,
        }),
      },
      deletionProtection: isPilot,
      removalPolicy: isPilot ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY,
    });

    this.userPoolClient = this.userPool.addClient("HumanApiClient", {
      userPoolClientName: `warehouse-vpc-${props.environment}-human-api`,
      authFlows: {
        adminUserPassword: false,
        custom: false,
        userPassword: false,
        userSrp: true,
      },
      accessTokenValidity: Duration.minutes(15),
      idTokenValidity: Duration.minutes(15),
      refreshTokenValidity: Duration.hours(8),
      disableOAuth: true,
      enableTokenRevocation: true,
      generateSecret: false,
      preventUserExistenceErrors: true,
    });
  }
}
