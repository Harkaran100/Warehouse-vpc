import assert from "node:assert/strict";
import test from "node:test";

import { App, aws_logs as logs } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";
import { retentionFor } from "../lib/platform-observability.js";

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
  template.resourceCountIs("AWS::EC2::NatGateway", 0);
  template.resourceCountIs("AWS::RDS::DBCluster", 0);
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
