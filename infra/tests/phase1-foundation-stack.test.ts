import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { App, aws_logs as logs } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";
import { retentionFor } from "../lib/platform-observability.js";

const WEB_SOURCE_PATH = fileURLToPath(new URL("../../web", import.meta.url));

test("the foundation provisions bounded observability without unrelated resources", () => {
  const app = new App();
  const stack = new Phase1FoundationStack(app, "ScaffoldTest");
  const template = Template.fromStack(stack);

  assert.equal(stack.stackName, "ScaffoldTest");
  template.resourceCountIs("AWS::Logs::LogGroup", 2);
  template.hasResourceProperties("AWS::Logs::LogGroup", { RetentionInDays: 14 });
  template.resourceCountIs("AWS::CloudWatch::Alarm", 3);
  template.resourceCountIs("AWS::CloudWatch::Dashboard", 1);
  template.resourceCountIs("AWS::SNS::Topic", 1);
  template.resourceCountIs("AWS::SNS::Subscription", 0);
  template.resourceCountIs("AWS::Cognito::UserPool", 1);
  template.resourceCountIs("AWS::Cognito::UserPoolClient", 1);
  template.resourceCountIs("AWS::S3::Bucket", 1);
  template.resourceCountIs("AWS::KMS::Key", 1);
  template.resourceCountIs("AWS::EC2::NatGateway", 0);
  template.resourceCountIs("AWS::RDS::DBCluster", 0);
});

test("agent ingress is invoked only by its broker-enriched AWS IoT rule", () => {
  const app = new App();
  const stack = new Phase1FoundationStack(app, "AgentRequestTransportTest", {
    agentRequestIngressFunctionArn:
      "arn:aws:lambda:us-east-1:123456789012:function:agent-request-ingress",
  });
  const template = Template.fromStack(stack);

  template.hasResourceProperties("AWS::IoT::TopicRule", {
    TopicRulePayload: {
      Actions: [{ Lambda: { FunctionArn: "arn:aws:lambda:us-east-1:123456789012:function:agent-request-ingress" } }],
      AwsIotSqlVersion: "2016-03-23",
      RuleDisabled: false,
      Sql: "SELECT principal() AS certificate_principal, topic() AS mqtt_topic, * FROM 'warehouse-vpc/v1/+/requests'",
    },
  });
  template.hasResourceProperties("AWS::Lambda::Permission", {
    Action: "lambda:InvokeFunction",
    FunctionName: "arn:aws:lambda:us-east-1:123456789012:function:agent-request-ingress",
    Principal: "iot.amazonaws.com",
    SourceAccount: { Ref: "AWS::AccountId" },
    SourceArn: Match.anyValue(),
  });
});

test("evidence storage is private, versioned, encrypted, and lifecycle bounded", () => {
  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "EvidenceStorageTest", {
      environmentMode: "test",
    }),
  );

  template.hasResourceProperties("AWS::KMS::Key", {
    Description: "Warehouse VPC test evidence encryption",
    EnableKeyRotation: true,
    PendingWindowInDays: 7,
  });
  template.hasResourceProperties("AWS::S3::Bucket", {
    BucketEncryption: {
      ServerSideEncryptionConfiguration: [
        {
          BucketKeyEnabled: true,
          ServerSideEncryptionByDefault: {
            KMSMasterKeyID: Match.anyValue(),
            SSEAlgorithm: "aws:kms",
          },
        },
      ],
    },
    LifecycleConfiguration: {
      Rules: [
        {
          AbortIncompleteMultipartUpload: { DaysAfterInitiation: 1 },
          ExpirationInDays: 30,
          Id: "ExpireEvidenceBytes",
          NoncurrentVersionExpiration: { NoncurrentDays: 30 },
          Prefix: "evidence/v1/",
          Status: "Enabled",
        },
        {
          ExpiredObjectDeleteMarker: true,
          Id: "RemoveExpiredDeleteMarkers",
          Prefix: "evidence/v1/",
          Status: "Enabled",
        },
      ],
    },
    OwnershipControls: { Rules: [{ ObjectOwnership: "BucketOwnerEnforced" }] },
    PublicAccessBlockConfiguration: {
      BlockPublicAcls: true,
      BlockPublicPolicy: true,
      IgnorePublicAcls: true,
      RestrictPublicBuckets: true,
    },
    VersioningConfiguration: { Status: "Enabled" },
  });
  template.hasResourceProperties("AWS::S3::BucketPolicy", {
    PolicyDocument: {
      Statement: [
        {
          Action: "s3:*",
          Condition: { Bool: { "aws:SecureTransport": "false" } },
          Effect: "Deny",
          Principal: { AWS: "*" },
          Resource: Match.anyValue(),
        },
      ],
      Version: "2012-10-17",
    },
  });
});

test("pilot evidence is retained while disposable evidence is deletion eligible", () => {
  const disposableTemplate = Template.fromStack(
    new Phase1FoundationStack(new App(), "DisposableEvidence", {
      environmentMode: "test",
    }),
  );
  disposableTemplate.hasResource("AWS::S3::Bucket", {
    DeletionPolicy: "Delete",
    UpdateReplacePolicy: "Delete",
  });
  disposableTemplate.hasResource("AWS::KMS::Key", {
    DeletionPolicy: "Delete",
    UpdateReplacePolicy: "Delete",
  });

  const pilotTemplate = Template.fromStack(
    new Phase1FoundationStack(new App(), "RetainedEvidence", {
      environmentMode: "pilot",
    }),
  );
  pilotTemplate.hasResource("AWS::S3::Bucket", {
    DeletionPolicy: "Retain",
    UpdateReplacePolicy: "Retain",
  });
  pilotTemplate.hasResource("AWS::KMS::Key", {
    DeletionPolicy: "Retain",
    UpdateReplacePolicy: "Retain",
  });
});

test("human identity is invite-only with bounded revocable password sessions", () => {
  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "IdentityTest", { environmentMode: "test" }),
  );

  template.hasResourceProperties("AWS::Cognito::UserPool", {
    AdminCreateUserConfig: { AllowAdminCreateUserOnly: true },
    AccountRecoverySetting: {
      RecoveryMechanisms: [{ Name: "verified_email", Priority: 1 }],
    },
    MfaConfiguration: "OFF",
    Policies: {
      PasswordPolicy: {
        MinimumLength: 16,
        RequireLowercase: true,
        RequireNumbers: true,
        RequireSymbols: true,
        RequireUppercase: true,
        TemporaryPasswordValidityDays: 7,
      },
    },
    UsernameAttributes: ["email"],
    Schema: Match.arrayWith([
      {
        AttributeDataType: "String",
        Mutable: false,
        Name: "tenant_bootstrap_id",
        StringAttributeConstraints: { MaxLength: "35", MinLength: "35" },
      },
    ]),
    UserPoolName: "warehouse-vpc-test-humans",
  });
  template.hasResourceProperties("AWS::Cognito::UserPoolClient", {
    AccessTokenValidity: 15,
    AllowedOAuthFlowsUserPoolClient: false,
    EnableTokenRevocation: true,
    ExplicitAuthFlows: ["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
    GenerateSecret: false,
    IdTokenValidity: 15,
    PreventUserExistenceErrors: "ENABLED",
    RefreshTokenValidity: 480,
    TokenValidityUnits: {
      AccessToken: "minutes",
      IdToken: "minutes",
      RefreshToken: "minutes",
    },
    ClientName: "warehouse-vpc-test-human-api",
  });
});

test("tenant bootstrap is a direct IAM-only operation with no browser entry point", () => {
  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "TenantBootstrapTest", {
      tenantBootstrapFunctionArn:
        "arn:aws:lambda:us-east-1:123456789012:function:tenant-bootstrap",
      tenantBootstrapOperatorRoleArn:
        "arn:aws:iam::123456789012:role/warehouse-vpc-tenant-bootstrap-operator",
    }),
  );

  template.hasResourceProperties("AWS::Lambda::Permission", {
    Action: "lambda:InvokeFunction",
    FunctionName: "arn:aws:lambda:us-east-1:123456789012:function:tenant-bootstrap",
    Principal: "arn:aws:iam::123456789012:role/warehouse-vpc-tenant-bootstrap-operator",
  });
  template.resourceCountIs("AWS::ApiGatewayV2::Api", 0);
  assert.throws(
    () =>
      new Phase1FoundationStack(new App(), "IncompleteTenantBootstrap", {
        tenantBootstrapFunctionArn:
          "arn:aws:lambda:us-east-1:123456789012:function:tenant-bootstrap",
      }),
    /tenantBootstrapFunctionArn and tenantBootstrapOperatorRoleArn/,
  );
});

test("pilot identity is deletion-protected while disposable environments are not", () => {
  const disposableApp = new App();
  const testTemplate = Template.fromStack(
    new Phase1FoundationStack(disposableApp, "DisposableIdentity", {
      environmentMode: "development",
    }),
  );
  testTemplate.hasResource("AWS::Cognito::UserPool", {
    DeletionPolicy: "Delete",
    UpdateReplacePolicy: "Delete",
    Properties: { DeletionProtection: "INACTIVE" },
  });

  const pilotApp = new App();
  const pilotTemplate = Template.fromStack(
    new Phase1FoundationStack(pilotApp, "ProtectedIdentity", { environmentMode: "pilot" }),
  );
  pilotTemplate.hasResource("AWS::Cognito::UserPool", {
    DeletionPolicy: "Retain",
    UpdateReplacePolicy: "Retain",
    Properties: { DeletionProtection: "ACTIVE" },
  });
});

test("development/test retain logs for 14 days and future pilot for 30 days", () => {
  assert.equal(retentionFor("development"), logs.RetentionDays.TWO_WEEKS);
  assert.equal(retentionFor("test"), logs.RetentionDays.TWO_WEEKS);
  assert.equal(retentionFor("pilot"), logs.RetentionDays.ONE_MONTH);

  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "PilotTest", { environmentMode: "pilot" }),
  );
  template.hasResourceProperties("AWS::Logs::LogGroup", { RetentionInDays: 30 });
});

test("every actionable alarm routes only to configurable operational email", () => {
  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "EmailTest", {
      environmentMode: "test",
      operationalEmail: "founder.synthetic@example.test",
    }),
  );

  template.hasResourceProperties("AWS::SNS::Subscription", {
    Protocol: "email",
    Endpoint: "founder.synthetic@example.test",
  });
  template.resourceCountIs("AWS::SNS::Subscription", 1);
  const alarms = template.findResources("AWS::CloudWatch::Alarm");
  assert.equal(Object.keys(alarms).length, 3);
  const exercised = new Set<string>();
  for (const alarm of Object.values(alarms)) {
    const properties = alarm.Properties as Record<string, unknown>;
    assert.deepEqual(properties["TreatMissingData"], "notBreaching");
    assert.ok(Array.isArray(properties["AlarmActions"]));
    assert.equal((properties["AlarmActions"] as unknown[]).length, 1);
    exercised.add(`${properties["MetricName"]}:${properties["Threshold"]}`);
  }
  assert.deepEqual(exercised, new Set([
    "ApiErrorCount:5",
    "OutboxQuarantineCount:1",
    "EvidenceVerificationFailureCount:1",
  ]));
  const rendered = JSON.stringify(template.toJSON());
  assert.equal(rendered.includes('"Protocol":"sms"'), false);
  assert.equal(rendered.includes("notification_intent"), false);
});

test("an invalid operational recipient fails synthesis", () => {
  const app = new App();
  assert.throws(
    () =>
      new Phase1FoundationStack(app, "InvalidEmailTest", {
        operationalEmail: "not-an-email",
      }),
    /operationalEmail/,
  );
});

test("administration delivery is private, same-origin, and explicitly deployment configured", () => {
  const app = new App();
  const template = Template.fromStack(
    new Phase1FoundationStack(app, "HumanAdministrationDeliveryTest", {
      environmentMode: "test",
      humanApiFunctionArn: "arn:aws:lambda:us-east-1:123456789012:function:human-api",
      humanWebAssetPath: WEB_SOURCE_PATH,
    }),
  );

  template.resourceCountIs("AWS::ApiGatewayV2::Api", 1);
  template.resourceCountIs("AWS::CloudFront::Distribution", 1);
  template.hasResourceProperties("AWS::S3::Bucket", {
    PublicAccessBlockConfiguration: {
      BlockPublicAcls: true,
      BlockPublicPolicy: true,
      IgnorePublicAcls: true,
      RestrictPublicBuckets: true,
    },
    VersioningConfiguration: { Status: "Enabled" },
  });
  template.hasResourceProperties("AWS::CloudFront::Distribution", {
    DistributionConfig: {
      CacheBehaviors: [
        Match.objectLike({
          PathPattern: "/api/v1/*",
          ViewerProtocolPolicy: "https-only",
        }),
      ],
      DefaultCacheBehavior: Match.objectLike({ ViewerProtocolPolicy: "redirect-to-https" }),
      Origins: Match.arrayWith([
        Match.objectLike({
          DomainName: {
            "Fn::Select": [
              2,
              { "Fn::Split": ["/", { "Fn::GetAtt": Match.anyValue() }] },
            ],
          },
        }),
      ]),
    },
  });
  template.resourceCountIs("Custom::CDKBucketDeployment", 1);
  const rendered = JSON.stringify(template.toJSON());
  assert.equal(rendered.includes("Access-Control-Allow-Origin"), false);
});

test("administration delivery rejects half-configured deployment inputs", () => {
  assert.throws(
    () => new Phase1FoundationStack(new App(), "InvalidHumanDelivery", {
      humanApiFunctionArn: "arn:aws:lambda:us-east-1:123456789012:function:human-api",
    }),
    /humanApiFunctionArn and humanWebAssetPath/,
  );
});
