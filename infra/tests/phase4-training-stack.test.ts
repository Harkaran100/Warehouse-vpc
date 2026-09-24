import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { App } from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";

import {
  P4_TRAINING_BUCKET_PREFIX,
  P4_TRAINING_LOG_GROUP_NAME,
  P4_TRAINING_REPOSITORY_NAME,
  P4_TRAINING_ROLE_NAME,
  Phase4TrainingStack,
} from "../lib/phase4-training-stack.js";

const ACCOUNT = "123456789012";

const phase4Template = (): Template => Template.fromStack(
  new Phase4TrainingStack(new App({ analyticsReporting: false }), "Phase4TrainingTest", {
    awsAccountId: ACCOUNT,
  }),
);

test("P4-016 training stack is absent from ordinary application deployment", async () => {
  const app = await readFile(new URL("../bin/app.ts", import.meta.url), "utf8");
  assert.doesNotMatch(app, /Phase4TrainingStack|WarehouseVpcP4016Training/);
});

test("P4-016 synthesis is account and region bound with no deployable job", () => {
  const template = phase4Template();
  const document = template.toJSON();

  assert.deepEqual(document.Parameters.ComputePacketSha256, {
    AllowedPattern: "^[0-9a-f]{64}$",
    ConstraintDescription: "must be the exact approved G4-COMPUTE packet SHA-256",
    Description: "Approved P4-016 compute/staging packet identity",
    Type: "String",
  });
  assert.deepEqual(document.Parameters.PackageManifestSha256, {
    AllowedPattern: "^[0-9a-f]{64}$",
    ConstraintDescription: "must be the exact P4-016 CUDA package-manifest SHA-256",
    Description: "Exact P4-016 CUDA package identity",
    Type: "String",
  });
  assert.deepEqual(document.Parameters.CudaActionSha256, {
    AllowedPattern: "^[0-9a-f]{64}$",
    ConstraintDescription: "must be the exact P4-016 CUDA action SHA-256",
    Description: "Exact P4-016 CUDA action identity",
    Type: "String",
  });
  template.resourceCountIs("AWS::SageMaker::TrainingJob", 0);
  template.resourceCountIs("AWS::SageMaker::NotebookInstance", 0);
  template.resourceCountIs("AWS::SageMaker::Domain", 0);
  template.resourceCountIs("AWS::EC2::VPC", 0);
  template.resourceCountIs("AWS::EC2::NatGateway", 0);
  assert.equal(document.Parameters.BootstrapVersion, undefined);
  assert.equal(document.Rules, undefined);
});

test("P4-016 storage and image resources are private, immutable and retained", () => {
  const template = phase4Template();

  template.hasResourceProperties("AWS::S3::Bucket", {
    BucketEncryption: {
      ServerSideEncryptionConfiguration: [
        { ServerSideEncryptionByDefault: { SSEAlgorithm: "AES256" } },
      ],
    },
    BucketName: `${P4_TRAINING_BUCKET_PREFIX}-${ACCOUNT}-us-east-1`,
    OwnershipControls: { Rules: [{ ObjectOwnership: "BucketOwnerEnforced" }] },
    PublicAccessBlockConfiguration: {
      BlockPublicAcls: true,
      BlockPublicPolicy: true,
      IgnorePublicAcls: true,
      RestrictPublicBuckets: true,
    },
    VersioningConfiguration: { Status: "Enabled" },
  });
  template.hasResourceProperties("AWS::ECR::Repository", {
    EmptyOnDelete: false,
    ImageScanningConfiguration: { ScanOnPush: true },
    ImageTagMutability: "IMMUTABLE",
    LifecyclePolicy: Match.objectLike({ LifecyclePolicyText: Match.anyValue() }),
    RepositoryName: P4_TRAINING_REPOSITORY_NAME,
  });
  template.hasResource("AWS::S3::Bucket", { DeletionPolicy: "Retain" });
  template.hasResource("AWS::ECR::Repository", { DeletionPolicy: "Retain" });
  template.hasResourceProperties("AWS::Logs::LogGroup", {
    LogGroupName: P4_TRAINING_LOG_GROUP_NAME,
    RetentionInDays: 30,
  });
});

test("P4-016 role is SageMaker-only and data permissions are prefix scoped", () => {
  const template = phase4Template();

  template.hasResourceProperties("AWS::IAM::Role", {
    AssumeRolePolicyDocument: {
      Statement: [Match.objectLike({ Principal: { Service: "sagemaker.amazonaws.com" } })],
    },
    RoleName: P4_TRAINING_ROLE_NAME,
  });
  template.hasResourceProperties("AWS::IAM::Policy", {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: ["s3:GetBucketLocation", "s3:ListBucket"],
          Condition: {
            StringLike: {
              "s3:prefix": Match.arrayWith([
                Match.objectLike({ "Fn::Join": Match.anyValue() }),
              ]),
            },
          },
          Sid: "ListOnlyP4016Prefixes",
        }),
        Match.objectLike({
          Action: ["s3:GetObject", "s3:GetObjectVersion"],
          Sid: "ReadOnlyExactP4016Inputs",
        }),
        Match.objectLike({
          Action: ["s3:AbortMultipartUpload", "s3:PutObject"],
          Sid: "WriteOnlyP4016Results",
        }),
        Match.objectLike({
          Action: [
            "ecr:BatchCheckLayerAvailability",
            "ecr:BatchGetImage",
            "ecr:GetDownloadUrlForLayer",
          ],
          Sid: "PullOnlyExactTrainingRepository",
        }),
      ]),
    },
  });

  const document = template.toJSON();
  const rendered = JSON.stringify(document);
  assert.doesNotMatch(rendered, /AdministratorAccess|AmazonSageMakerFullAccess/);
  assert.doesNotMatch(rendered, /ecr:\*|iam:PassRole/);
  assert.doesNotMatch(
    rendered,
    /p4-016\\\/(?:input|control|checkpoints|output)\\\/\*|p4-016\/(?:input|control|checkpoints|output)\/\*/,
  );
  for (const parameter of ["PackageManifestSha256", "CudaActionSha256", "ComputePacketSha256"]) {
    assert.match(rendered, new RegExp(`\\"Ref\\":\\"${parameter}\\"`));
  }
  const policies = Object.values(document.Resources) as Array<{
    Type: string;
    Properties?: {
      PolicyDocument?: {
        Statement?: Array<{
          Action: string | string[];
          Effect: string;
          Resource?: unknown;
          Sid?: string;
        }>;
      };
    };
  }>;
  const allowActions = policies
    .filter((resource) => resource.Type === "AWS::IAM::Policy")
    .flatMap((resource) => resource.Properties?.PolicyDocument?.Statement ?? [])
    .filter((statement) => statement.Effect === "Allow")
    .flatMap((statement) => Array.isArray(statement.Action) ? statement.Action : [statement.Action]);
  assert.ok(!allowActions.includes("s3:*"));
  assert.ok(!allowActions.includes("ecr:*"));

  const policy = policies.find((resource) => resource.Type === "AWS::IAM::Policy");
  const statements = policy?.Properties?.PolicyDocument?.Statement ?? [];
  const logGroupCreate = statements.find(
    (statement) => statement.Sid === "EnsureTrainingLogGroup",
  );
  const logWrite = statements.find((statement) => statement.Sid === "WriteOnlyTrainingLogs");
  const logDescribe = statements.find(
    (statement) => statement.Sid === "DescribeTrainingLogStreams",
  );
  assert.deepEqual(logGroupCreate?.Action, "logs:CreateLogGroup");
  assert.deepEqual(logGroupCreate?.Resource, {
    "Fn::Join": [
      "",
      [
        "arn:",
        { Ref: "AWS::Partition" },
        `:logs:us-east-1:${ACCOUNT}:log-group:${P4_TRAINING_LOG_GROUP_NAME}`,
      ],
    ],
  });
  assert.deepEqual(logWrite?.Resource, {
    "Fn::Join": [
      "",
      [
        "arn:",
        { Ref: "AWS::Partition" },
        `:logs:us-east-1:${ACCOUNT}:log-group:${P4_TRAINING_LOG_GROUP_NAME}:*`,
      ],
    ],
  });
  assert.deepEqual(logDescribe?.Resource, {
    "Fn::Join": [
      "",
      [
        "arn:",
        { Ref: "AWS::Partition" },
        `:logs:us-east-1:${ACCOUNT}:log-group:${P4_TRAINING_LOG_GROUP_NAME}`,
      ],
    ],
  });
  assert.doesNotMatch(rendered, /TrainingJobs:\*:log-stream:\*/);
});

test("P4-016 stack validates exact account and region inputs", () => {
  assert.throws(
    () => new Phase4TrainingStack(new App(), "BadAccount", { awsAccountId: "123" }),
    /12-digit AWS account ID/,
  );
  assert.throws(
    () => new Phase4TrainingStack(new App(), "BadRegion", {
      awsAccountId: ACCOUNT,
      env: { account: ACCOUNT, region: "us-west-2" },
    }),
    /restricted to us-east-1/,
  );
});
