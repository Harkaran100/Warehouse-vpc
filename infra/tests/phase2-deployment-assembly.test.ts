import assert from "node:assert/strict";
import test from "node:test";

import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";

import { Phase2DeploymentBootstrapStack } from "../lib/phase2-deployment-bootstrap-stack.js";
import { Phase2DeploymentStack } from "../lib/phase2-deployment-stack.js";

const COMMIT = "0123456789abcdef0123456789abcdef01234567";
const BOUNDARY_ARN = "arn:aws:iam::123456789012:policy/warehouse-vpc-development-boundary";

const deploymentTemplate = (): Template => Template.fromStack(
  new Phase2DeploymentStack(new App(), "Phase2DeploymentTest", {
    administrationDomainName: "admin.example.test",
    agentDomainName: "agent.example.test",
    artifactBucketName: "warehouse-vpc-synthetic-artifacts",
    artifactCommit: COMMIT,
    applicationArtifactKey: `phase2/${COMMIT}/application.zip`,
    applicationArtifactVersion: "synthetic-version-id",
    certificateArn: "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-4000-8000-000000000000",
    deploymentBoundaryArn: BOUNDARY_ARN,
    hostedZoneId: "Z0000000000000000000",
    hostedZoneName: "example.test",
    iotCredentialProviderEndpoint: "synthetic.credentials.iot.us-east-1.amazonaws.com",
    iotDataEndpoint: "synthetic-ats.iot.us-east-1.amazonaws.com",
  }),
);

test("P2-026 deployment identity trusts only the exact branch or signed-in operator", () => {
  const template = Template.fromStack(
    new Phase2DeploymentBootstrapStack(new App(), "Phase2BootstrapTest"),
  );

  template.resourceCountIs("AWS::IAM::OIDCProvider", 1);
  template.hasResourceProperties("AWS::IAM::OIDCProvider", {
    ClientIdList: ["sts.amazonaws.com"],
    Url: "https:" + "//token.actions.githubusercontent.com",
  });
  template.hasResourceProperties("AWS::IAM::Role", {
    RoleName: "warehouse-vpc-development-deployer",
    MaxSessionDuration: 3600,
    AssumeRolePolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: "sts:AssumeRoleWithWebIdentity",
          Condition: {
            StringEquals: {
              "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
              "token.actions.githubusercontent.com:sub":
                "repo:Harkaran100/Warehouse-vpc:ref:refs/heads/main",
            },
          },
        }),
        Match.objectLike({
          Action: "sts:AssumeRole",
          Condition: {
            "Fn::If": [
              "BootstrapOperatorIsUser",
              { Bool: { "aws:MultiFactorAuthPresent": "true" } },
              { Ref: "AWS::NoValue" },
            ],
          },
          Principal: { AWS: { Ref: "BootstrapOperatorArn" } },
        }),
      ]),
    },
  });
  template.resourceCountIs("AWS::IAM::AccessKey", 0);
  template.resourceCountIs("AWS::IAM::User", 0);
  template.hasResourceProperties("AWS::IAM::Role", {
    RoleName: "warehouse-vpc-development-deployer",
    Policies: Match.arrayWith([
      Match.objectLike({
        PolicyDocument: {
          Statement: Match.arrayWith([
            Match.objectLike({
              Action: "lambda:InvokeFunction",
              Resource: Match.arrayWith([
                {
                  "Fn::Join": [
                    "",
                    [
                      "arn:",
                      { Ref: "AWS::Partition" },
                      ":lambda:",
                      { Ref: "AWS::Region" },
                      ":",
                      { Ref: "AWS::AccountId" },
                      ":function:warehouse-vpc-development-migration",
                    ],
                  ],
                },
              ]),
            }),
            Match.objectLike({
              Sid: "VerifyAndRefreshExactDevelopmentDelivery",
              Action: Match.arrayWith(["iot:DescribeEndpoint"]),
              Resource: "*",
            }),
            Match.objectLike({
              Sid: "VerifyExactAgentIngressConfiguration",
              Action: "lambda:GetFunctionConfiguration",
              Resource: {
                "Fn::Join": [
                  "",
                  [
                    "arn:",
                    { Ref: "AWS::Partition" },
                    ":lambda:",
                    { Ref: "AWS::Region" },
                    ":",
                    { Ref: "AWS::AccountId" },
                    ":function:warehouse-vpc-development-agent-ingress",
                  ],
                ],
              },
            }),
          ]),
        },
      }),
    ]),
  });
  assert.equal(template.toJSON().Parameters?.BootstrapVersion, undefined);
});

test("P2-026 boundary blocks fixed-cost networking and long-lived credentials", () => {
  const template = Template.fromStack(
    new Phase2DeploymentBootstrapStack(new App(), "Phase2BoundaryTest"),
  );

  template.hasResourceProperties("AWS::IAM::ManagedPolicy", {
    ManagedPolicyName: "warehouse-vpc-development-boundary",
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Effect: "Deny",
          Action: Match.arrayWith([
            "ec2:CreateNatGateway",
            "ec2:CreateVpcEndpointServiceConfiguration",
          ]),
        }),
        Match.objectLike({
          Effect: "Deny",
          Action: "ec2:CreateVpcEndpoint",
          Resource: {
            "Fn::Join": [
              "",
              [
                "arn:",
                { Ref: "AWS::Partition" },
                ":ec2:",
                { Ref: "AWS::Region" },
                ":",
                { Ref: "AWS::AccountId" },
                ":vpc-endpoint/*",
              ],
            ],
          },
          Condition: { StringNotLike: { "ec2:VpceServiceName": "com.amazonaws.*.s3" } },
        }),
        Match.objectLike({
          Effect: "Deny",
          Action: Match.arrayWith(["iam:CreateAccessKey", "iam:CreateUser"]),
        }),
      ]),
    },
  });
});

test("P2-028 boundary permits only API invocation, not API administration", () => {
  const resources = Template.fromStack(
    new Phase2DeploymentBootstrapStack(new App(), "Phase2AgentApiBoundaryTest"),
  ).toJSON().Resources as Record<
    string,
    { Type: string; Properties?: Record<string, unknown> }
  >;
  const boundary = Object.values(resources).find((resource) =>
    resource.Type === "AWS::IAM::ManagedPolicy"
    && resource.Properties?.ManagedPolicyName === "warehouse-vpc-development-boundary"
  );
  assert.ok(boundary);
  const document = JSON.stringify(boundary.Properties?.PolicyDocument);
  assert.match(document, /execute-api:Invoke/);
  assert.match(document, /development\/POST\/api\/v1\/agent\/certificates\/\*\/credential-delivery/);
  assert.match(document, /development\/POST\/api\/v1\/agent\/certificates\/\*\/credential-lifecycle/);
  assert.doesNotMatch(document, /execute-api:\*/);
});

test("P2-026 permits only the exact required service-linked roles", () => {
  const template = Template.fromStack(
    new Phase2DeploymentBootstrapStack(new App(), "Phase2ServiceLinkedRoleTest"),
  );

  for (const serviceName of ["rds.amazonaws.com", "ops.apigateway.amazonaws.com"]) {
    template.hasResourceProperties("AWS::IAM::ManagedPolicy", {
      PolicyDocument: {
        Statement: Match.arrayWith([
          Match.objectLike({
            Effect: "Allow",
            Action: Match.arrayWith(["iam:CreateServiceLinkedRole", "iam:GetRole"]),
            Condition: { StringEqualsIfExists: { "iam:AWSServiceName": serviceName } },
          }),
        ]),
      },
    });
  }
});

test("P2-026 network is private dual-stack, no-NAT, and has only an S3 gateway endpoint", () => {
  const template = deploymentTemplate();

  template.resourceCountIs("AWS::EC2::VPC", 1);
  assert.equal(template.toJSON().Parameters?.BootstrapVersion, undefined);
  template.resourceCountIs("AWS::EC2::VPCCidrBlock", 1);
  template.resourceCountIs("AWS::EC2::InternetGateway", 0);
  template.resourceCountIs("AWS::EC2::NatGateway", 0);
  template.resourceCountIs("AWS::EC2::EgressOnlyInternetGateway", 1);
  template.resourceCountIs("AWS::EC2::VPCEndpoint", 1);
  template.hasResourceProperties("AWS::EC2::VPCEndpoint", {
    ServiceName: { "Fn::Join": Match.anyValue() },
    VpcEndpointType: "Gateway",
  });
  template.hasResourceProperties("AWS::EC2::Subnet", {
    AssignIpv6AddressOnCreation: true,
    Ipv6CidrBlock: Match.anyValue(),
    MapPublicIpOnLaunch: false,
  });
  template.allResourcesProperties("AWS::Lambda::Function", {
    Environment: {
      Variables: Match.objectLike({
        WAREHOUSE_VPC_IOT_DATA_ENDPOINT:
          "synthetic-ats.iot.us-east-1.amazonaws.com",
      }),
    },
  });
});

test("P2-026 database is one private zero-minimum Aurora writer", () => {
  const template = deploymentTemplate();

  template.resourceCountIs("AWS::RDS::DBCluster", 1);
  template.resourceCountIs("AWS::RDS::DBInstance", 1);
  template.hasResourceProperties("AWS::RDS::DBCluster", {
    BackupRetentionPeriod: 1,
    DatabaseName: "warehouse_vpc",
    DeletionProtection: false,
    Engine: "aurora-postgresql",
    EngineVersion: "16.13",
    ServerlessV2ScalingConfiguration: {
      MaxCapacity: 2,
      MinCapacity: 0,
      SecondsUntilAutoPause: 600,
    },
    StorageEncrypted: true,
  });
  template.hasResourceProperties("AWS::RDS::DBInstance", {
    DBInstanceClass: "db.serverless",
    PubliclyAccessible: false,
  });
});

test("P2-026 uses immutable code and an explicit migration runner", () => {
  const template = deploymentTemplate();

  template.resourceCountIs("AWS::Lambda::Function", 5);
  template.hasResourceProperties("AWS::Lambda::Function", {
    FunctionName: "warehouse-vpc-development-migration",
    Handler: "warehouse_vpc.cloud.deployment.migration_handler",
    Timeout: 300,
    Code: {
      S3Bucket: "warehouse-vpc-synthetic-artifacts",
      S3Key: `phase2/${COMMIT}/application.zip`,
      S3ObjectVersion: "synthetic-version-id",
    },
  });
  template.resourceCountIs("AWS::IAM::Role", 6);
  for (const suffix of ["human-api", "agent-ingress", "migration", "tenant-bootstrap", "agent-credential-api"]) {
    template.hasResourceProperties("AWS::IAM::Role", {
      RoleName: `warehouse-vpc-development-${suffix}`,
      PermissionsBoundary: BOUNDARY_ARN,
    });
  }
});

test("P2-026 remains deployable in a new account without Lambda reservations", () => {
  const template = deploymentTemplate();

  template.resourceCountIs("AWS::Logs::LogGroup", 7);
  template.allResourcesProperties("AWS::Logs::LogGroup", {
    RetentionInDays: 14,
  });
  for (const resource of Object.values(template.toJSON().Resources ?? {})) {
    if ((resource as { Type?: string }).Type === "AWS::Lambda::Function") {
      assert.equal(
        (resource as { Properties?: { VpcConfig?: { Ipv6AllowedForDualStack?: boolean } } })
          .Properties?.VpcConfig?.Ipv6AllowedForDualStack,
        true,
      );
      assert.equal(
        (resource as { Properties?: { ReservedConcurrentExecutions?: number } }).Properties
          ?.ReservedConcurrentExecutions,
        undefined,
      );
    }
  }
});

test("P2-026 composes API, device, secret, evidence, identity, and static delivery boundaries", () => {
  const template = deploymentTemplate();

  template.resourceCountIs("AWS::ApiGatewayV2::Api", 1);
  template.resourceCountIs("AWS::ApiGateway::RestApi", 1);
  template.hasResourceProperties("AWS::ApiGateway::RestApi", {
    DisableExecuteApiEndpoint: true,
  });
  template.hasResourceProperties("AWS::ApiGateway::DomainName", {
    DomainName: "agent.example.test",
    EndpointConfiguration: { Types: ["REGIONAL"] },
    SecurityPolicy: "TLS_1_2",
  });
  const resources = template.toJSON().Resources as Record<
    string,
    { Type: string; Properties?: Record<string, unknown> }
  >;
  const agentDomain = Object.values(resources).find((resource) =>
    resource.Type === "AWS::ApiGateway::DomainName"
    && resource.Properties?.DomainName === "agent.example.test"
  );
  assert.ok(agentDomain);
  assert.equal("MutualTlsAuthentication" in (agentDomain.Properties ?? {}), false);
  template.resourceCountIs("AWS::IoT::RoleAlias", 1);
  template.hasResourceProperties("AWS::IoT::RoleAlias", {
    CredentialDurationSeconds: 900,
    RoleAlias: "warehouse-vpc-development-agent-credential",
  });
  template.hasResourceProperties("AWS::ApiGateway::Method", {
    AuthorizationType: "AWS_IAM",
    HttpMethod: "POST",
  });
  template.resourceCountIs("AWS::Cognito::UserPool", 1);
  template.resourceCountIs("AWS::IoT::TopicRule", 1);
  template.resourceCountIs("AWS::SecretsManager::Secret", 1);
  template.hasResourceProperties("AWS::IAM::Policy", {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: Match.arrayWith(["secretsmanager:GetSecretValue"]),
          Resource: {
            "Fn::Join": [
              "",
              [
                "arn:",
                { Ref: "AWS::Partition" },
                ":secretsmanager:",
                { Ref: "AWS::Region" },
                ":",
                { Ref: "AWS::AccountId" },
                ":secret:warehouse-vpc/credentials/v1/cred_*",
              ],
            ],
          },
        }),
      ]),
    },
  });
  template.hasResourceProperties("AWS::IAM::Policy", {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: Match.arrayWith([
            "secretsmanager:CreateSecret",
            "secretsmanager:UpdateSecretVersionStage",
          ]),
          Resource: {
            "Fn::Join": [
              "",
              [
                "arn:",
                { Ref: "AWS::Partition" },
                ":secretsmanager:",
                { Ref: "AWS::Region" },
                ":",
                { Ref: "AWS::AccountId" },
                ":secret:warehouse-vpc/credentials/v1/cred_*",
              ],
            ],
          },
        }),
      ]),
    },
  });
  assert.doesNotMatch(
    JSON.stringify(template.toJSON()),
    /warehouse-vpc\/development\/cameras/,
  );
  template.resourceCountIs("AWS::KMS::Key", 1);
  template.resourceCountIs("AWS::CloudFront::Distribution", 1);
  template.hasResourceProperties("AWS::CloudFront::Distribution", {
    DistributionConfig: {
      Aliases: ["admin.example.test"],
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
      ViewerCertificate: {
        AcmCertificateArn: Match.anyValue(),
        MinimumProtocolVersion: "TLSv1.2_2021",
        SslSupportMethod: "sni-only",
      },
    },
  });
  template.resourceCountIs("AWS::Route53::RecordSet", 3);
  template.resourceCountIs("AWS::S3::Bucket", 3);
  template.hasResourceProperties("AWS::S3::Bucket", {
    OwnershipControls: { Rules: [{ ObjectOwnership: "ObjectWriter" }] },
  });
  template.hasResourceProperties("AWS::IoT::TopicRule", {
    TopicRulePayload: {
      AwsIotSqlVersion: "2016-03-23",
      RuleDisabled: false,
      Sql: "SELECT encode(*, 'base64') AS request_base64, principal() AS certificate_principal, topic() AS mqtt_topic FROM 'warehouse-vpc/v1/+/requests'",
    },
  });

  for (const resource of Object.values(resources)) {
    if (resource.Type !== "AWS::S3::Bucket") continue;
    const publicBlock = resource.Properties?.PublicAccessBlockConfiguration;
    assert.deepEqual(publicBlock, {
      BlockPublicAcls: true,
      BlockPublicPolicy: true,
      IgnorePublicAcls: true,
      RestrictPublicBuckets: true,
    });
  }
});

test("P2-028 pairing authorizes AWS IoT policy operations on their actual resource types", () => {
  const resources = deploymentTemplate().toJSON().Resources as Record<
    string,
    { Type: string; Properties?: Record<string, unknown> }
  >;
  const humanPolicy = Object.values(resources).find((resource) =>
    resource.Type === "AWS::IAM::Policy"
    && JSON.stringify(resource.Properties?.Roles).includes("HumanApiRole"),
  );
  assert.ok(humanPolicy);
  const statements = (humanPolicy.Properties?.PolicyDocument as {
    Statement: Array<{ Action: string | string[]; Resource: unknown }>;
  }).Statement;
  const statementFor = (action: string) => statements.find((statement) =>
    (Array.isArray(statement.Action) ? statement.Action : [statement.Action]).includes(action),
  );

  const attach = statementFor("iot:AttachPolicy");
  assert.ok(attach);
  assert.match(JSON.stringify(attach.Resource), /:cert\/\*/);
  assert.doesNotMatch(JSON.stringify(attach.Resource), /:policy\//);

  const create = statementFor("iot:CreatePolicy");
  assert.ok(create);
  assert.match(JSON.stringify(create.Resource), /:policy\/warehouse-vpc-agent-\*/);
  for (const action of [
    "iot:CreatePolicyVersion",
    "iot:DeletePolicyVersion",
    "iot:GetPolicyVersion",
    "iot:ListPolicyVersions",
  ]) {
    const versioned = statementFor(action);
    assert.ok(versioned);
    assert.match(JSON.stringify(versioned.Resource), /:policy\/warehouse-vpc-agent-\*/);
  }

  const list = statementFor("iot:ListAttachedPolicies");
  assert.ok(list);
  assert.deepEqual(list.Resource, "*");
});

test("P2-028 device credentials are temporary and certificate-path scoped", () => {
  const resources = deploymentTemplate().toJSON().Resources as Record<
    string,
    { Type: string; Properties?: Record<string, unknown> }
  >;
  const deviceRole = Object.values(resources).find((resource) =>
    resource.Type === "AWS::IAM::Role"
    && resource.Properties?.RoleName === "warehouse-vpc-development-agent-credential"
  );
  assert.ok(deviceRole);
  const trust = JSON.stringify(deviceRole.Properties?.AssumeRolePolicyDocument);
  assert.match(trust, /credentials\.iot\.amazonaws\.com/);
  assert.match(trust, /aws:SourceAccount/);
  assert.match(trust, /rolealias\/warehouse-vpc-development-agent-credential/);

  const rolePolicy = Object.values(resources).find((resource) =>
    resource.Type === "AWS::IAM::Policy"
    && JSON.stringify(resource.Properties?.Roles).includes("AgentCredentialDeviceRole")
  );
  assert.ok(rolePolicy);
  const authority = JSON.stringify(rolePolicy.Properties?.PolicyDocument);
  assert.match(authority, /credentials-iot:AwsCertificateId/);
  assert.match(authority, /credential-delivery/);
  assert.match(authority, /credential-lifecycle/);
  assert.doesNotMatch(authority, /execute-api:\*/);

  const signedMethods = Object.values(resources).filter((resource) =>
    resource.Type === "AWS::ApiGateway::Method"
    && resource.Properties?.AuthorizationType === "AWS_IAM"
  );
  assert.equal(signedMethods.length, 2);
});

test("P2-028 agent ingress has only exact response, shadow, and evidence-object authority", () => {
  const template = deploymentTemplate();
  const resources = template.toJSON().Resources as Record<
    string,
    { Type: string; Properties?: Record<string, unknown> }
  >;
  const policy = Object.values(resources).find((resource) =>
    resource.Type === "AWS::IAM::Policy"
    && JSON.stringify(resource.Properties?.Roles).includes("AgentIngressRole"),
  );
  assert.ok(policy);
  const document = JSON.stringify(policy.Properties?.PolicyDocument);
  for (const exactValue of [
    "iot:Publish",
    "warehouse-vpc/v1/inst_*/responses",
    "iot:UpdateThingShadow",
    "thing/inst_*",
    "s3:GetObjectVersion",
    "s3:PutObject",
    "s3:ListBucketVersions",
    "evidence/v1/*",
  ]) {
    assert.ok(document.includes(exactValue), `missing ${exactValue}`);
  }
  assert.equal(document.includes('"iot:*"'), false);
  assert.equal(document.includes('"s3:*"'), false);
});

test("P2-026 rejects mutable or mismatched artifact inputs", () => {
  assert.throws(
    () => new Phase2DeploymentStack(new App(), "ShortCommit", {
      artifactBucketName: "synthetic",
      administrationDomainName: "admin.example.test",
      agentDomainName: "agent.example.test",
      artifactCommit: "abc",
      applicationArtifactKey: "phase2/abc/application.zip",
      applicationArtifactVersion: "version",
      certificateArn: "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-4000-8000-000000000000",
      deploymentBoundaryArn: BOUNDARY_ARN,
      hostedZoneId: "Z0000000000000000000",
      hostedZoneName: "example.test",
      iotCredentialProviderEndpoint: "synthetic.credentials.iot.us-east-1.amazonaws.com",
      iotDataEndpoint: "synthetic-ats.iot.us-east-1.amazonaws.com",
    }),
    /full lowercase Git commit SHA/,
  );
  assert.throws(
    () => new Phase2DeploymentStack(new App(), "WrongKey", {
      artifactBucketName: "synthetic",
      administrationDomainName: "admin.example.test",
      agentDomainName: "agent.example.test",
      artifactCommit: COMMIT,
      applicationArtifactKey: "phase2/other/application.zip",
      applicationArtifactVersion: "version",
      certificateArn: "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-4000-8000-000000000000",
      deploymentBoundaryArn: BOUNDARY_ARN,
      hostedZoneId: "Z0000000000000000000",
      hostedZoneName: "example.test",
      iotCredentialProviderEndpoint: "synthetic.credentials.iot.us-east-1.amazonaws.com",
      iotDataEndpoint: "synthetic-ats.iot.us-east-1.amazonaws.com",
    }),
    /namespaced by artifactCommit/,
  );
});

test("P2-028 rejects a generic or wrong-region IoT data endpoint", () => {
  for (const iotDataEndpoint of [
    "data-ats.iot.us-east-1.api.aws",
    "synthetic-ats.iot.us-west-2.amazonaws.com",
  ]) {
    assert.throws(
      () => new Phase2DeploymentStack(new App(), `WrongEndpoint${iotDataEndpoint.length}`, {
        administrationDomainName: "admin.example.test",
        agentDomainName: "agent.example.test",
        artifactBucketName: "synthetic",
        artifactCommit: COMMIT,
        applicationArtifactKey: `phase2/${COMMIT}/application.zip`,
        applicationArtifactVersion: "version",
        certificateArn: "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-4000-8000-000000000000",
        deploymentBoundaryArn: BOUNDARY_ARN,
        hostedZoneId: "Z0000000000000000000",
        hostedZoneName: "example.test",
        iotCredentialProviderEndpoint: "synthetic.credentials.iot.us-east-1.amazonaws.com",
        iotDataEndpoint,
      }),
      /account-specific us-east-1 ATS endpoint/,
    );
  }
});
