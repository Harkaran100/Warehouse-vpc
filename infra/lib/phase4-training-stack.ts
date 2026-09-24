import {
  ArnFormat,
  Aws,
  BootstraplessSynthesizer,
  CfnOutput,
  CfnParameter,
  Duration,
  RemovalPolicy,
  Stack,
  Tags,
  type StackProps,
  aws_ecr as ecr,
  aws_iam as iam,
  aws_logs as logs,
  aws_s3 as s3,
} from "aws-cdk-lib";
import type { Construct } from "constructs";

export const P4_TRAINING_REGION = "us-east-1";
export const P4_TRAINING_BUCKET_PREFIX = "warehouse-vpc-p4-016";
export const P4_TRAINING_REPOSITORY_NAME = "warehouse-vpc/p4-016-training";
export const P4_TRAINING_ROLE_NAME = "warehouse-vpc-p4-016-sagemaker-training";
export const P4_TRAINING_LOG_GROUP_NAME = "/aws/sagemaker/TrainingJobs";

export interface Phase4TrainingStackProps extends StackProps {
  readonly awsAccountId: string;
}

/**
 * Non-application, temporary P4-016 training resources.
 *
 * This stack is deliberately absent from bin/app.ts. It can be synthesized
 * only through the dedicated Phase 4 entry point and its resources are retained
 * until an explicitly approved teardown. It contains no training job and no
 * assets, so synthesis cannot push an image, stage data, or start compute.
 */
export class Phase4TrainingStack extends Stack {
  public constructor(scope: Construct, id: string, props: Phase4TrainingStackProps) {
    if (!/^[0-9]{12}$/.test(props.awsAccountId)) {
      throw new Error("awsAccountId must be one exact 12-digit AWS account ID");
    }
    if (props.env?.region !== undefined && props.env.region !== P4_TRAINING_REGION) {
      throw new Error(`P4-016 training is restricted to ${P4_TRAINING_REGION}`);
    }
    if (props.env?.account !== undefined && props.env.account !== props.awsAccountId) {
      throw new Error("stack environment account does not match awsAccountId");
    }
    super(scope, id, {
      ...props,
      env: { account: props.awsAccountId, region: P4_TRAINING_REGION },
      synthesizer: props.synthesizer ?? new BootstraplessSynthesizer(),
    });

    const computePacketSha256 = new CfnParameter(this, "ComputePacketSha256", {
      allowedPattern: "^[0-9a-f]{64}$",
      constraintDescription: "must be the exact approved G4-COMPUTE packet SHA-256",
      description: "Approved P4-016 compute/staging packet identity",
      type: "String",
    });
    const packageManifestSha256 = new CfnParameter(this, "PackageManifestSha256", {
      allowedPattern: "^[0-9a-f]{64}$",
      constraintDescription: "must be the exact P4-016 CUDA package-manifest SHA-256",
      description: "Exact P4-016 CUDA package identity",
      type: "String",
    });
    const cudaActionSha256 = new CfnParameter(this, "CudaActionSha256", {
      allowedPattern: "^[0-9a-f]{64}$",
      constraintDescription: "must be the exact P4-016 CUDA action SHA-256",
      description: "Exact P4-016 CUDA action identity",
      type: "String",
    });

    Tags.of(this).add("warehouse-vpc:environment", "development");
    Tags.of(this).add("warehouse-vpc:owner", "warehouse-vpc");
    Tags.of(this).add("warehouse-vpc:phase", "phase-4");
    Tags.of(this).add("warehouse-vpc:ticket", "p4-016");
    Tags.of(this).add(
      "warehouse-vpc:compute-packet",
      computePacketSha256.valueAsString,
      { excludeResourceTypes: ["aws:cdk:stack"] },
    );

    const bucketName = `${P4_TRAINING_BUCKET_PREFIX}-${props.awsAccountId}-${P4_TRAINING_REGION}`;
    const bucket = new s3.Bucket(this, "TrainingBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      bucketName,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      removalPolicy: RemovalPolicy.RETAIN,
      versioned: true,
    });

    const repository = new ecr.Repository(this, "TrainingRepository", {
      emptyOnDelete: false,
      encryption: ecr.RepositoryEncryption.AES_256,
      imageScanOnPush: true,
      imageTagMutability: ecr.TagMutability.IMMUTABLE,
      lifecycleRules: [
        {
          description: "Remove only untagged, unreferenced build remnants after seven days",
          maxImageAge: Duration.days(7),
          rulePriority: 1,
          tagStatus: ecr.TagStatus.UNTAGGED,
        },
      ],
      removalPolicy: RemovalPolicy.RETAIN,
      repositoryName: P4_TRAINING_REPOSITORY_NAME,
    });

    const logGroup = new logs.LogGroup(this, "TrainingLogGroup", {
      logGroupName: P4_TRAINING_LOG_GROUP_NAME,
      removalPolicy: RemovalPolicy.RETAIN,
      retention: logs.RetentionDays.ONE_MONTH,
    });
    const logGroupPolicyArn = Stack.of(this).formatArn({
      arnFormat: ArnFormat.COLON_RESOURCE_NAME,
      resource: "log-group",
      resourceName: P4_TRAINING_LOG_GROUP_NAME,
      service: "logs",
    });

    const role = new iam.Role(this, "TrainingExecutionRole", {
      assumedBy: new iam.ServicePrincipal("sagemaker.amazonaws.com"),
      description: "Least-privilege execution role for bounded P4-016 SageMaker training",
      maxSessionDuration: Duration.hours(1),
      roleName: P4_TRAINING_ROLE_NAME,
    });

    const inputPrefix = `p4-016/input/${packageManifestSha256.valueAsString}/training`;
    const controlPrefix = `p4-016/control/${cudaActionSha256.valueAsString}`;
    const checkpointPrefix = `p4-016/checkpoints/${computePacketSha256.valueAsString}`;
    const outputPrefix = `p4-016/output/${computePacketSha256.valueAsString}`;

    role.addToPolicy(new iam.PolicyStatement({
      actions: ["s3:GetBucketLocation", "s3:ListBucket"],
      conditions: {
        StringLike: {
          "s3:prefix": [
            `${inputPrefix}/*`,
            `${controlPrefix}/*`,
            `${checkpointPrefix}/*`,
            `${outputPrefix}/*`,
          ],
        },
      },
      resources: [bucket.bucketArn],
      sid: "ListOnlyP4016Prefixes",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["s3:GetObject", "s3:GetObjectVersion"],
      resources: [
        bucket.arnForObjects(`${inputPrefix}/*`),
        bucket.arnForObjects(`${controlPrefix}/*`),
        bucket.arnForObjects(`${checkpointPrefix}/*`),
      ],
      sid: "ReadOnlyExactP4016Inputs",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["s3:AbortMultipartUpload", "s3:PutObject"],
      resources: [
        bucket.arnForObjects(`${checkpointPrefix}/*`),
        bucket.arnForObjects(`${outputPrefix}/*`),
      ],
      sid: "WriteOnlyP4016Results",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: [
        "ecr:BatchCheckLayerAvailability",
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer",
      ],
      resources: [repository.repositoryArn],
      sid: "PullOnlyExactTrainingRepository",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["ecr:GetAuthorizationToken"],
      resources: ["*"],
      sid: "GetEcrAuthorizationToken",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["logs:CreateLogGroup"],
      resources: [logGroupPolicyArn],
      sid: "EnsureTrainingLogGroup",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["logs:CreateLogStream", "logs:PutLogEvents"],
      resources: [`${logGroupPolicyArn}:*`],
      sid: "WriteOnlyTrainingLogs",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["logs:DescribeLogStreams"],
      resources: [logGroupPolicyArn],
      sid: "DescribeTrainingLogStreams",
    }));
    role.addToPolicy(new iam.PolicyStatement({
      actions: ["cloudwatch:PutMetricData"],
      resources: ["*"],
      sid: "PublishSageMakerMetrics",
    }));

    new CfnOutput(this, "TrainingBucketName", { value: bucket.bucketName });
    new CfnOutput(this, "TrainingRepositoryArn", { value: repository.repositoryArn });
    new CfnOutput(this, "TrainingRoleArn", { value: role.roleArn });
    new CfnOutput(this, "TrainingLogGroupArn", { value: logGroup.logGroupArn });
    new CfnOutput(this, "BoundAccountId", { value: Aws.ACCOUNT_ID });
    new CfnOutput(this, "BoundRegion", { value: Aws.REGION });
  }
}
