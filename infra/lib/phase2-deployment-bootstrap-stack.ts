import {
  ArnFormat,
  Aws,
  BootstraplessSynthesizer,
  CfnCondition,
  CfnOutput,
  CfnParameter,
  Duration,
  Fn,
  RemovalPolicy,
  Stack,
  Tags,
  type StackProps,
  aws_iam as iam,
  aws_s3 as s3,
} from "aws-cdk-lib";
import type { Construct } from "constructs";

export interface Phase2DeploymentBootstrapStackProps extends StackProps {
  readonly githubBranch?: string;
  readonly githubRepository?: string;
}

const DEPLOYMENT_STACK_NAME = "warehouse-vpc-development";

/**
 * One-time, development-only deployment authority.
 *
 * This stack deliberately contains no CDK assets and can be deployed as a
 * plain CloudFormation template by the accountable bootstrap operator. Daily
 * deployment then uses the short-lived role below; no access key is created.
 */
export class Phase2DeploymentBootstrapStack extends Stack {
  public constructor(
    scope: Construct,
    id: string,
    props: Phase2DeploymentBootstrapStackProps = {},
  ) {
    super(scope, id, {
      ...props,
      synthesizer: props.synthesizer ?? new BootstraplessSynthesizer(),
    });

    const repository = props.githubRepository ?? "Harkaran100/Warehouse-vpc";
    const branch = props.githubBranch ?? "main";
    const operatorArn = new CfnParameter(this, "BootstrapOperatorArn", {
      description: "Private IAM ARN of the exact signed-in development operator principal",
      type: "String",
      allowedPattern: "^arn:aws:iam::[0-9]{12}:(user|role)/[A-Za-z0-9+=,.@_/-]+$",
      constraintDescription: "must be one exact IAM user or role ARN",
    });
    const operatorKind = new CfnParameter(this, "BootstrapOperatorKind", {
      description: "Whether the exact operator principal is an IAM user or a signed-in role",
      type: "String",
      allowedValues: ["role", "user"],
    });
    const operatorIsUser = new CfnCondition(this, "BootstrapOperatorIsUser", {
      expression: Fn.conditionEquals(operatorKind.valueAsString, "user"),
    });

    Tags.of(this).add("warehouse-vpc:environment", "development");
    Tags.of(this).add("warehouse-vpc:owner", "warehouse-vpc");
    Tags.of(this).add("warehouse-vpc:phase", "phase-2");

    const boundary = new iam.ManagedPolicy(this, "DeploymentBoundary", {
      managedPolicyName: "warehouse-vpc-development-boundary",
      description: "Maximum permissions for Warehouse VPC development deployment resources",
      statements: [
        new iam.PolicyStatement({
          sid: "ApprovedDevelopmentServices",
          effect: iam.Effect.ALLOW,
          actions: [
            "acm:DescribeCertificate",
            "apigateway:*",
            "cloudformation:*",
            "cloudfront:*",
            "cloudwatch:*",
            "cognito-idp:*",
            "ec2:*",
            "iot:*",
            "kms:*",
            "lambda:*",
            "logs:*",
            "rds:*",
            "route53:*",
            "s3:*",
            "secretsmanager:*",
            "sns:*",
            "sqs:*",
            "xray:*",
          ],
          resources: ["*"],
        }),
        new iam.PolicyStatement({
          sid: "CertificateBoundAgentApiOnly",
          effect: iam.Effect.ALLOW,
          actions: ["execute-api:Invoke"],
          resources: ["credential-delivery", "credential-lifecycle"].map((operation) =>
            this.formatArn({
              service: "execute-api",
              resource: "*",
              resourceName: `development/POST/api/v1/agent/certificates/*/${operation}`,
              arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
            }),
          ),
        }),
        new iam.PolicyStatement({
          sid: "BoundedRoleManagement",
          effect: iam.Effect.ALLOW,
          actions: [
            "iam:AttachRolePolicy",
            "iam:CreateRole",
            "iam:DeleteRole",
            "iam:DeleteRolePolicy",
            "iam:DetachRolePolicy",
            "iam:GetRole",
            "iam:GetRolePolicy",
            "iam:PassRole",
            "iam:PutRolePolicy",
            "iam:TagRole",
            "iam:UntagRole",
            "iam:UpdateAssumeRolePolicy",
          ],
          resources: [this.formatArn({ service: "iam", region: "", resource: "role/warehouse-vpc-development-*" })],
        }),
        new iam.PolicyStatement({
          sid: "RdsServiceLinkedRoleOnly",
          effect: iam.Effect.ALLOW,
          actions: ["iam:CreateServiceLinkedRole", "iam:GetRole"],
          resources: [this.formatArn({
            service: "iam",
            region: "",
            resource: "role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS",
          })],
          conditions: { StringEqualsIfExists: { "iam:AWSServiceName": "rds.amazonaws.com" } },
        }),
        new iam.PolicyStatement({
          sid: "ApiGatewayServiceLinkedRoleOnly",
          effect: iam.Effect.ALLOW,
          actions: ["iam:CreateServiceLinkedRole", "iam:GetRole"],
          resources: [this.formatArn({
            service: "iam",
            region: "",
            resource: "role/aws-service-role/ops.apigateway.amazonaws.com/AWSServiceRoleForAPIGateway",
          })],
          conditions: {
            StringEqualsIfExists: { "iam:AWSServiceName": "ops.apigateway.amazonaws.com" },
          },
        }),
        new iam.PolicyStatement({
          sid: "ProhibitFixedCostNetworkPaths",
          effect: iam.Effect.DENY,
          actions: [
            "ec2:CreateNatGateway",
            "ec2:CreateVpcEndpointServiceConfiguration",
          ],
          resources: ["*"],
        }),
        new iam.PolicyStatement({
          sid: "AllowOnlyTheFreeS3GatewayEndpoint",
          effect: iam.Effect.DENY,
          actions: ["ec2:CreateVpcEndpoint"],
          // VpceServiceName is available only while EC2 authorizes the new
          // vpc-endpoint resource. Scoping this deny to that resource avoids
          // denying the supporting VPC and route-table authorizations, where
          // the condition key is absent.
          resources: [this.formatArn({
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
            resource: "vpc-endpoint",
            resourceName: "*",
            service: "ec2",
          })],
          conditions: { StringNotLike: { "ec2:VpceServiceName": "com.amazonaws.*.s3" } },
        }),
        new iam.PolicyStatement({
          sid: "ProhibitLongLivedOrHumanIdentityCreation",
          effect: iam.Effect.DENY,
          actions: [
            "iam:CreateAccessKey",
            "iam:CreateLoginProfile",
            "iam:CreateUser",
            "iam:DeleteUser",
            "iam:UpdateAccessKey",
          ],
          resources: ["*"],
        }),
        new iam.PolicyStatement({
          sid: "ProhibitPublicDatabaseAndBucketChanges",
          effect: iam.Effect.DENY,
          actions: ["rds:CreateDBInstance", "s3:PutAccountPublicAccessBlock"],
          resources: ["*"],
          conditions: { BoolIfExists: { "rds:PubliclyAccessible": "true" } },
        }),
      ],
    });

    const artifactBucket = new s3.Bucket(this, "ArtifactBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      lifecycleRules: [{ expiration: Duration.days(14), noncurrentVersionExpiration: Duration.days(7) }],
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      removalPolicy: RemovalPolicy.DESTROY,
      versioned: true,
    });

    const executionRole = new iam.Role(this, "CloudFormationExecutionRole", {
      roleName: "warehouse-vpc-development-cloudformation",
      assumedBy: new iam.ServicePrincipal("cloudformation.amazonaws.com"),
      description: "Bounded CloudFormation execution for the development stack only",
      maxSessionDuration: Duration.hours(1),
      permissionsBoundary: boundary,
    });
    executionRole.addToPolicy(new iam.PolicyStatement({
      sid: "ExecuteApprovedDevelopmentComposition",
      actions: [
        "acm:DescribeCertificate",
        "apigateway:*", "cloudfront:*", "cloudwatch:*", "cognito-idp:*", "ec2:*",
        "iot:*", "kms:*", "lambda:*", "logs:*", "rds:*", "s3:*",
        "secretsmanager:*", "sns:*", "sqs:*",
        "route53:*", "xray:*",
      ],
      resources: ["*"],
    }));
    executionRole.addToPolicy(new iam.PolicyStatement({
      sid: "CreateOnlyBoundedRuntimeRoles",
      actions: ["iam:CreateRole"],
      resources: [this.formatArn({ service: "iam", region: "", resource: "role/warehouse-vpc-development-*" })],
      conditions: { StringEquals: { "iam:PermissionsBoundary": boundary.managedPolicyArn } },
    }));
    executionRole.addToPolicy(new iam.PolicyStatement({
      sid: "ManageOnlyNamedRuntimeRoles",
      actions: [
        "iam:AttachRolePolicy", "iam:DeleteRole", "iam:DeleteRolePolicy", "iam:DetachRolePolicy",
        "iam:GetRole", "iam:GetRolePolicy", "iam:PassRole", "iam:PutRolePolicy", "iam:TagRole",
        "iam:UntagRole", "iam:UpdateAssumeRolePolicy",
      ],
      resources: [this.formatArn({ service: "iam", region: "", resource: "role/warehouse-vpc-development-*" })],
    }));
    executionRole.addToPolicy(new iam.PolicyStatement({
      sid: "CreateOnlyTheRdsServiceLinkedRole",
      actions: ["iam:CreateServiceLinkedRole", "iam:GetRole"],
      resources: [this.formatArn({
        service: "iam",
        region: "",
        resource: "role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS",
      })],
      conditions: { StringEqualsIfExists: { "iam:AWSServiceName": "rds.amazonaws.com" } },
    }));
    executionRole.addToPolicy(new iam.PolicyStatement({
      sid: "CreateOnlyTheApiGatewayServiceLinkedRole",
      actions: ["iam:CreateServiceLinkedRole", "iam:GetRole"],
      resources: [this.formatArn({
        service: "iam",
        region: "",
        resource: "role/aws-service-role/ops.apigateway.amazonaws.com/AWSServiceRoleForAPIGateway",
      })],
      conditions: {
        StringEqualsIfExists: { "iam:AWSServiceName": "ops.apigateway.amazonaws.com" },
      },
    }));

    const githubProvider = new iam.CfnOIDCProvider(this, "GitHubOidcProvider", {
      clientIdList: ["sts.amazonaws.com"],
      url: "https://token.actions.githubusercontent.com",
    });
    const deploymentRole = new iam.CfnRole(this, "DeploymentRole", {
      roleName: "warehouse-vpc-development-deployer",
      description: "Short-lived exact-repository deployment authority",
      maxSessionDuration: 3600,
      permissionsBoundary: boundary.managedPolicyArn,
      assumeRolePolicyDocument: {
        Version: "2012-10-17",
        Statement: [
          {
            Sid: "ExactRepositoryBranchOnly",
            Effect: "Allow",
            Principal: { Federated: githubProvider.attrArn },
            Action: "sts:AssumeRoleWithWebIdentity",
            Condition: {
              StringEquals: {
                "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                "token.actions.githubusercontent.com:sub": `repo:${repository}:ref:refs/heads/${branch}`,
              },
            },
          },
          {
            Sid: "NamedMfaOperatorOnly",
            Effect: "Allow",
            Principal: { AWS: operatorArn.valueAsString },
            Action: "sts:AssumeRole",
            Condition: Fn.conditionIf(
              operatorIsUser.logicalId,
              { Bool: { "aws:MultiFactorAuthPresent": "true" } },
              Aws.NO_VALUE,
            ),
          },
        ],
      },
      policies: [
        {
          policyName: "warehouse-vpc-development-deploy",
          policyDocument: {
            Version: "2012-10-17",
            Statement: [
              {
                Sid: "ExactStackOnly",
                Effect: "Allow",
                Action: [
                  "cloudformation:CreateChangeSet", "cloudformation:CreateStack",
                  "cloudformation:DeleteStack", "cloudformation:DescribeChangeSet",
                  "cloudformation:DescribeStackEvents", "cloudformation:DescribeStackResources",
                  "cloudformation:DescribeStacks", "cloudformation:ExecuteChangeSet",
                  "cloudformation:GetTemplate", "cloudformation:ListStackResources",
                  "cloudformation:UpdateStack", "cloudformation:ValidateTemplate",
                ],
                Resource: this.formatArn({
                  service: "cloudformation",
                  resource: "stack",
                  resourceName: `${DEPLOYMENT_STACK_NAME}/*`,
                }),
              },
              {
                Sid: "ArtifactObjectsOnly",
                Effect: "Allow",
                Action: ["s3:DeleteObject", "s3:GetObject", "s3:GetObjectVersion", "s3:PutObject"],
                Resource: artifactBucket.arnForObjects("phase2/*"),
              },
              {
                Sid: "ArtifactBucketInventory",
                Effect: "Allow",
                Action: ["s3:GetBucketLocation", "s3:ListBucket"],
                Resource: artifactBucket.bucketArn,
                Condition: { StringLike: { "s3:prefix": ["phase2/*"] } },
              },
              {
                Sid: "PassExactExecutionRole",
                Effect: "Allow",
                Action: "iam:PassRole",
                Resource: executionRole.roleArn,
                Condition: { StringEquals: { "iam:PassedToService": "cloudformation.amazonaws.com" } },
              },
              {
                Sid: "RunExplicitSerializedOperations",
                Effect: "Allow",
                Action: "lambda:InvokeFunction",
                Resource: [
                  this.formatArn({
                    arnFormat: ArnFormat.COLON_RESOURCE_NAME,
                    service: "lambda",
                    resource: "function",
                    resourceName: "warehouse-vpc-development-migration",
                  }),
                  this.formatArn({
                    arnFormat: ArnFormat.COLON_RESOURCE_NAME,
                    service: "lambda",
                    resource: "function",
                    resourceName: "warehouse-vpc-development-tenant-bootstrap",
                  }),
                ],
              },
              {
                Sid: "PublishAndRemoveExactDevelopmentObjects",
                Effect: "Allow",
                Action: [
                  "s3:DeleteObject", "s3:DeleteObjectVersion", "s3:GetBucketLocation",
                  "s3:ListBucket", "s3:ListBucketVersions", "s3:PutObject",
                ],
                Resource: [
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-web-${this.account}-${this.region}` }),
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-web-${this.account}-${this.region}/*` }),
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-evidence-${this.account}-${this.region}` }),
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-evidence-${this.account}-${this.region}/*` }),
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-logs-${this.account}-${this.region}` }),
                  this.formatArn({ service: "s3", region: "", account: "", resource: `warehouse-vpc-development-logs-${this.account}-${this.region}/*` }),
                ],
              },
              {
                Sid: "VerifyAndRefreshExactDevelopmentDelivery",
                Effect: "Allow",
                Action: [
                  "cloudfront:CreateInvalidation", "ec2:DescribeVpcEndpoints", "iot:DescribeEndpoint",
                ],
                Resource: "*",
              },
              {
                Sid: "VerifyExactAgentIngressConfiguration",
                Effect: "Allow",
                Action: "lambda:GetFunctionConfiguration",
                Resource: this.formatArn({
                  arnFormat: ArnFormat.COLON_RESOURCE_NAME,
                  service: "lambda",
                  resource: "function",
                  resourceName: "warehouse-vpc-development-agent-ingress",
                }),
              },
              {
                Sid: "VerifyOwnedDnsAndCertificateInputs",
                Effect: "Allow",
                Action: "acm:DescribeCertificate",
                Resource: this.formatArn({
                  service: "acm",
                  resource: "certificate",
                  resourceName: "*",
                }),
              },
              {
                Sid: "VerifyOwnedHostedZoneInput",
                Effect: "Allow",
                Action: "route53:GetHostedZone",
                Resource: "arn:aws:route53:::hostedzone/*",
              },
            ],
          },
        },
      ],
    });

    new CfnOutput(this, "ArtifactBucketName", { value: artifactBucket.bucketName });
    new CfnOutput(this, "DeploymentBoundaryArn", { value: boundary.managedPolicyArn });
    new CfnOutput(this, "DeploymentRoleArn", { value: deploymentRole.attrArn });
    new CfnOutput(this, "ExecutionRoleArn", { value: executionRole.roleArn });
  }
}
