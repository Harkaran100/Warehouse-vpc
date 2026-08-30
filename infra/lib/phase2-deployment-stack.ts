import {
  ArnFormat,
  BootstraplessSynthesizer,
  CfnOutput,
  Duration,
  Fn,
  RemovalPolicy,
  Stack,
  Tags,
  type StackProps,
  aws_apigateway as apigateway,
  aws_apigatewayv2 as apigatewayv2,
  aws_certificatemanager as certificatemanager,
  aws_cloudfront as cloudfront,
  aws_cloudfront_origins as origins,
  aws_ec2 as ec2,
  aws_iam as iam,
  aws_iot as iot,
  aws_lambda as lambda,
  aws_logs as logs,
  aws_rds as rds,
  aws_route53 as route53,
  aws_route53_targets as route53targets,
  aws_s3 as s3,
} from "aws-cdk-lib";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import type { Construct } from "constructs";

import { EvidenceStorage } from "./evidence-storage.js";
import { HumanIdentity } from "./human-identity.js";
import { PlatformObservability } from "./platform-observability.js";

export interface Phase2DeploymentStackProps extends StackProps {
  readonly artifactBucketName: string;
  readonly artifactCommit: string;
  readonly applicationArtifactKey: string;
  readonly applicationArtifactVersion: string;
  readonly administrationDomainName: string;
  readonly agentDomainName: string;
  readonly certificateArn: string;
  readonly deploymentBoundaryArn: string;
  readonly hostedZoneId: string;
  readonly hostedZoneName: string;
  readonly iotCredentialProviderEndpoint: string;
  readonly iotDataEndpoint: string;
}

/** Complete P2 development composition. It references immutable artifacts and has no asset synthesis. */
export class Phase2DeploymentStack extends Stack {
  public constructor(scope: Construct, id: string, props: Phase2DeploymentStackProps) {
    super(scope, id, {
      ...props,
      synthesizer: props.synthesizer ?? new BootstraplessSynthesizer(),
    });

    if (!/^[0-9a-f]{40}$/.test(props.artifactCommit)) {
      throw new Error("artifactCommit must be one full lowercase Git commit SHA");
    }
    if (!props.applicationArtifactKey.startsWith(`phase2/${props.artifactCommit}/`)) {
      throw new Error("applicationArtifactKey must be namespaced by artifactCommit");
    }
    if (props.applicationArtifactVersion.trim() === "") {
      throw new Error("applicationArtifactVersion is required for immutable Lambda code");
    }
    if (!/^[a-z0-9]+-ats\.iot\.us-east-1\.amazonaws\.com$/.test(props.iotDataEndpoint)) {
      throw new Error("iotDataEndpoint must be the account-specific us-east-1 ATS endpoint");
    }
    if (!/^[a-z0-9]+\.credentials\.iot\.us-east-1\.amazonaws\.com$/.test(props.iotCredentialProviderEndpoint)) {
      throw new Error("iotCredentialProviderEndpoint must be the account-specific us-east-1 endpoint");
    }

    const environment = "development";
    Tags.of(this).add("warehouse-vpc:environment", environment);
    Tags.of(this).add("warehouse-vpc:owner", "warehouse-vpc");
    Tags.of(this).add("warehouse-vpc:phase", "phase-2");
    Tags.of(this).add("warehouse-vpc:source-commit", props.artifactCommit);

    const boundary = iam.ManagedPolicy.fromManagedPolicyArn(
      this,
      "DeploymentBoundary",
      props.deploymentBoundaryArn,
    );
    iam.PermissionsBoundary.of(this).apply(boundary);

    new PlatformObservability(this, "Observability", { environment });
    const identity = new HumanIdentity(this, "HumanIdentity", { environment });
    const evidence = new EvidenceStorage(this, "EvidenceStorage", {
      bucketName: `warehouse-vpc-development-evidence-${this.account}-${this.region}`,
      environment,
    });

    const vpc = new ec2.Vpc(this, "DevelopmentVpc", {
      createInternetGateway: false,
      enableDnsHostnames: true,
      enableDnsSupport: true,
      ipAddresses: ec2.IpAddresses.cidr("10.42.0.0/20"),
      ipProtocol: ec2.IpProtocol.DUAL_STACK,
      ipv6Addresses: ec2.Ipv6Addresses.amazonProvided(),
      maxAzs: 2,
      natGateways: 0,
      // No resource uses the default group. Avoid CDK's custom-resource helper,
      // which would otherwise introduce an implicit bootstrap asset.
      restrictDefaultSecurityGroup: false,
      subnetConfiguration: [
        { cidrMask: 24, name: "application", subnetType: ec2.SubnetType.PRIVATE_WITH_EGRESS },
        { cidrMask: 24, name: "database", subnetType: ec2.SubnetType.PRIVATE_ISOLATED },
      ],
      vpcName: "warehouse-vpc-development",
    });
    vpc.addGatewayEndpoint("S3Gateway", { service: ec2.GatewayVpcEndpointAwsService.S3 });

    const applicationSecurityGroup = new ec2.SecurityGroup(this, "ApplicationSecurityGroup", {
      allowAllIpv6Outbound: false,
      allowAllOutbound: false,
      description: "Application egress over IPv6 and S3 gateway only",
      securityGroupName: "warehouse-vpc-development-application",
      vpc,
    });
    applicationSecurityGroup.addEgressRule(ec2.Peer.anyIpv6(), ec2.Port.tcp(443), "AWS HTTPS APIs over egress-only IPv6");
    applicationSecurityGroup.addEgressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(443), "S3 HTTPS through the gateway route only");
    const databaseSecurityGroup = new ec2.SecurityGroup(this, "DatabaseSecurityGroup", {
      allowAllOutbound: false,
      description: "Aurora ingress from application Lambdas only",
      securityGroupName: "warehouse-vpc-development-database",
      vpc,
    });
    databaseSecurityGroup.addIngressRule(applicationSecurityGroup, ec2.Port.tcp(5432), "PostgreSQL from application only");
    applicationSecurityGroup.addEgressRule(databaseSecurityGroup, ec2.Port.tcp(5432), "PostgreSQL to Aurora only");

    const cluster = new rds.DatabaseCluster(this, "Database", {
      backup: { retention: Duration.days(1) },
      cloudwatchLogsExports: ["postgresql"],
      credentials: rds.Credentials.fromGeneratedSecret("warehouse_vpc"),
      defaultDatabaseName: "warehouse_vpc",
      deletionProtection: false,
      engine: rds.DatabaseClusterEngine.auroraPostgres({
        version: rds.AuroraPostgresEngineVersion.VER_16_13,
      }),
      iamAuthentication: false,
      readers: [],
      removalPolicy: RemovalPolicy.DESTROY,
      securityGroups: [databaseSecurityGroup],
      serverlessV2AutoPauseDuration: Duration.minutes(10),
      serverlessV2MaxCapacity: 2,
      serverlessV2MinCapacity: 0,
      storageEncrypted: true,
      vpc,
      vpcSubnets: { subnetGroupName: "database" },
      writer: rds.ClusterInstance.serverlessV2("writer", { publiclyAccessible: false }),
    });

    const artifactBucket = s3.Bucket.fromBucketName(this, "ArtifactBucket", props.artifactBucketName);
    const certificate = certificatemanager.Certificate.fromCertificateArn(
      this,
      "DevelopmentCertificate",
      props.certificateArn,
    );
    const hostedZone = route53.HostedZone.fromHostedZoneAttributes(this, "DevelopmentHostedZone", {
      hostedZoneId: props.hostedZoneId,
      zoneName: props.hostedZoneName,
    });
    const code = lambda.Code.fromBucket(
      artifactBucket,
      props.applicationArtifactKey,
      props.applicationArtifactVersion,
    );
    const agentCredentialRoleAliasName = "warehouse-vpc-development-agent-credential";
    const agentCredentialRoleAliasArn = this.formatArn({
      service: "iot",
      resource: "rolealias",
      resourceName: agentCredentialRoleAliasName,
    });
    const agentCredentialDeviceRole = new iam.Role(this, "AgentCredentialDeviceRole", {
      assumedBy: new iam.ServicePrincipal("credentials.iot.amazonaws.com", {
        conditions: {
          ArnLike: { "aws:SourceArn": agentCredentialRoleAliasArn },
          StringEquals: { "aws:SourceAccount": this.account },
        },
      }),
      description: "Fifteen-minute certificate-scoped camera credential access",
      maxSessionDuration: Duration.hours(1),
      roleName: "warehouse-vpc-development-agent-credential",
    });
    const agentCredentialRoleAlias = new iot.CfnRoleAlias(this, "AgentCredentialRoleAlias", {
      credentialDurationSeconds: 900,
      roleAlias: agentCredentialRoleAliasName,
      roleArn: agentCredentialDeviceRole.roleArn,
    });
    const commonEnvironment = {
      AWS_USE_DUALSTACK_ENDPOINT: "true",
      WAREHOUSE_VPC_ARTIFACT_COMMIT: props.artifactCommit,
      WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ALIAS_ARN: agentCredentialRoleAliasArn,
      WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ARN: agentCredentialDeviceRole.roleArn,
      WAREHOUSE_VPC_DATABASE_HOST: cluster.clusterEndpoint.hostname,
      WAREHOUSE_VPC_DATABASE_NAME: "warehouse_vpc",
      WAREHOUSE_VPC_DATABASE_PORT: cluster.clusterEndpoint.port.toString(),
      WAREHOUSE_VPC_DATABASE_SECRET_ARN: cluster.secret?.secretArn ?? "",
      WAREHOUSE_VPC_ENVIRONMENT: environment,
      WAREHOUSE_VPC_EVIDENCE_BUCKET: evidence.bucket.bucketName,
      WAREHOUSE_VPC_EVIDENCE_KMS_KEY_ARN: evidence.encryptionKey.keyArn,
      WAREHOUSE_VPC_IOT_DATA_ENDPOINT: props.iotDataEndpoint,
      WAREHOUSE_VPC_USER_POOL_CLIENT_ID: identity.userPoolClient.userPoolClientId,
      WAREHOUSE_VPC_USER_POOL_ID: identity.userPool.userPoolId,
    };
    const functionDefaults: Omit<lambda.FunctionProps, "functionName" | "handler" | "role"> = {
      architecture: lambda.Architecture.ARM_64,
      code,
      environment: commonEnvironment,
      ipv6AllowedForDualStack: true,
      loggingFormat: lambda.LoggingFormat.JSON,
      memorySize: 512,
      runtime: lambda.Runtime.PYTHON_3_12,
      securityGroups: [applicationSecurityGroup],
      timeout: Duration.seconds(30),
      tracing: lambda.Tracing.ACTIVE,
      vpc,
      vpcSubnets: { subnetGroupName: "application" },
    };

    const runtimeRole = (id: string, suffix: string): iam.Role => {
      const role = new iam.Role(this, id, {
        assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
        description: `Warehouse VPC development ${suffix} Lambda runtime`,
        managedPolicies: [
          iam.ManagedPolicy.fromAwsManagedPolicyName("service-role/AWSLambdaBasicExecutionRole"),
          iam.ManagedPolicy.fromAwsManagedPolicyName("service-role/AWSLambdaVPCAccessExecutionRole"),
        ],
        roleName: `warehouse-vpc-development-${suffix}`,
      });
      return role;
    };
    const runtimeLogGroup = (id: string, suffix: string): logs.LogGroup =>
      new logs.LogGroup(this, id, {
        logGroupName: `/warehouse-vpc/development/runtime/${suffix}`,
        removalPolicy: RemovalPolicy.DESTROY,
        retention: logs.RetentionDays.TWO_WEEKS,
      });

    const humanApi = new lambda.Function(this, "HumanApiFunction", {
      ...functionDefaults,
      functionName: "warehouse-vpc-development-human-api",
      handler: "warehouse_vpc.cloud.deployment.human_api_handler",
      logGroup: runtimeLogGroup("HumanApiLogGroup", "human-api"),
      role: runtimeRole("HumanApiRole", "human-api"),
    });
    const agentIngress = new lambda.Function(this, "AgentIngressFunction", {
      ...functionDefaults,
      functionName: "warehouse-vpc-development-agent-ingress",
      handler: "warehouse_vpc.cloud.deployment.agent_ingress_handler",
      logGroup: runtimeLogGroup("AgentIngressLogGroup", "agent-ingress"),
      role: runtimeRole("AgentIngressRole", "agent-ingress"),
    });
    const migration = new lambda.Function(this, "MigrationFunction", {
      ...functionDefaults,
      functionName: "warehouse-vpc-development-migration",
      handler: "warehouse_vpc.cloud.deployment.migration_handler",
      logGroup: runtimeLogGroup("MigrationLogGroup", "migration"),
      memorySize: 1024,
      role: runtimeRole("MigrationRole", "migration"),
      timeout: Duration.minutes(5),
    });
    const tenantBootstrap = new lambda.Function(this, "TenantBootstrapFunction", {
      ...functionDefaults,
      functionName: "warehouse-vpc-development-tenant-bootstrap",
      handler: "warehouse_vpc.cloud.deployment.tenant_bootstrap_handler",
      logGroup: runtimeLogGroup("TenantBootstrapLogGroup", "tenant-bootstrap"),
      role: runtimeRole("TenantBootstrapRole", "tenant-bootstrap"),
    });
    const agentCredentialApi = new lambda.Function(this, "AgentCredentialApiFunction", {
      ...functionDefaults,
      functionName: "warehouse-vpc-development-agent-credential-api",
      handler: "warehouse_vpc.cloud.deployment.agent_credential_handler",
      logGroup: runtimeLogGroup("AgentCredentialApiLogGroup", "agent-credential-api"),
      role: runtimeRole("AgentCredentialApiRole", "agent-credential-api"),
    });
    for (const fn of [humanApi, agentIngress, migration, tenantBootstrap, agentCredentialApi]) {
      cluster.secret?.grantRead(fn);
    }
    evidence.bucket.grantRead(humanApi, "evidence/v1/*");
    evidence.encryptionKey.grantDecrypt(humanApi);
    agentIngress.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:GetObjectVersion", "s3:PutObject"],
      resources: [evidence.bucket.arnForObjects("evidence/v1/*")],
    }));
    agentIngress.addToRolePolicy(new iam.PolicyStatement({
      actions: ["s3:ListBucketVersions"],
      conditions: { StringLike: { "s3:prefix": ["evidence/v1/*"] } },
      resources: [evidence.bucket.bucketArn],
    }));
    evidence.encryptionKey.grantEncryptDecrypt(agentIngress);
    agentIngress.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:Publish"],
      resources: [this.formatArn({
        service: "iot",
        resource: "topic",
        resourceName: "warehouse-vpc/v1/inst_*/responses",
      })],
    }));
    agentIngress.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:UpdateThingShadow"],
      resources: [this.formatArn({ service: "iot", resource: "thing", resourceName: "inst_*" })],
    }));
    const cameraCredentialSecrets = this.formatArn({
      arnFormat: ArnFormat.COLON_RESOURCE_NAME,
      service: "secretsmanager",
      resource: "secret",
      resourceName: "warehouse-vpc/credentials/v1/cred_*",
    });
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: [
        "secretsmanager:CreateSecret", "secretsmanager:DeleteSecret", "secretsmanager:DescribeSecret",
        "secretsmanager:GetSecretValue", "secretsmanager:ListSecretVersionIds",
        "secretsmanager:PutSecretValue", "secretsmanager:TagResource", "secretsmanager:UpdateSecret",
        "secretsmanager:UpdateSecretVersionStage",
      ],
      resources: [cameraCredentialSecrets],
    }));
    agentCredentialApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["secretsmanager:GetSecretValue"],
      resources: [cameraCredentialSecrets],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["cognito-idp:GetUser"],
      resources: [identity.userPool.userPoolArn],
    }));
    tenantBootstrap.addToRolePolicy(new iam.PolicyStatement({
      actions: ["cognito-idp:AdminCreateUser", "cognito-idp:AdminGetUser", "cognito-idp:ListUsers"],
      resources: [identity.userPool.userPoolArn],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:CreateCertificateFromCsr", "iot:DescribeEndpoint", "iot:ListCertificates"],
      resources: ["*"],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:DeleteCertificate", "iot:DescribeCertificate", "iot:UpdateCertificate"],
      resources: [this.formatArn({ service: "iot", resource: "cert", resourceName: "*" })],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: [
        "iot:CreatePolicy", "iot:CreatePolicyVersion", "iot:DeletePolicy",
        "iot:DeletePolicyVersion", "iot:GetPolicy", "iot:GetPolicyVersion",
        "iot:ListPolicyVersions",
      ],
      resources: [this.formatArn({ service: "iot", resource: "policy", resourceName: "warehouse-vpc-agent-*" })],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:AttachPolicy", "iot:DetachPolicy"],
      resources: [this.formatArn({ service: "iot", resource: "cert", resourceName: "*" })],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:ListAttachedPolicies"],
      resources: ["*"],
    }));
    humanApi.addToRolePolicy(new iam.PolicyStatement({
      actions: ["iot:DescribeThing", "iot:GetThingShadow", "iot:UpdateThingShadow"],
      resources: [this.formatArn({ service: "iot", resource: "thing", resourceName: "inst_*" })],
    }));

    const agentApi = new apigateway.RestApi(this, "AgentCredentialApi", {
      cloudWatchRole: false,
      deployOptions: { stageName: "development" },
      disableExecuteApiEndpoint: true,
      endpointTypes: [apigateway.EndpointType.REGIONAL],
      policy: new iam.PolicyDocument({
        statements: [new iam.PolicyStatement({
          actions: ["execute-api:Invoke"],
          conditions: {
            ArnNotEquals: { "aws:PrincipalArn": agentCredentialDeviceRole.roleArn },
          },
          effect: iam.Effect.DENY,
          principals: [new iam.AnyPrincipal()],
          resources: ["execute-api:/*"],
        })],
      }),
      restApiName: "warehouse-vpc-development-agent-credential-api",
    });
    const agentIntegration = new apigateway.LambdaIntegration(agentCredentialApi, {
      allowTestInvoke: false,
      proxy: true,
    });
    const agentRoot = agentApi.root.addResource("api").addResource("v1").addResource("agent");
    const agentCertificate = agentRoot.addResource("certificates").addResource("{certificate_principal}");
    for (const operation of ["credential-delivery", "credential-lifecycle"]) {
      agentCertificate.addResource(operation).addMethod("POST", agentIntegration, {
        authorizationType: apigateway.AuthorizationType.IAM,
      });
    }
    const certificatePolicyVariable = "${credentials-iot:AwsCertificateId}";
    agentCredentialDeviceRole.addToPolicy(new iam.PolicyStatement({
      actions: ["execute-api:Invoke"],
      resources: ["credential-delivery", "credential-lifecycle"].map((operation) =>
        agentApi.arnForExecuteApi(
          "POST",
          `/api/v1/agent/certificates/${certificatePolicyVariable}/${operation}`,
          "development",
        ),
      ),
    }));
    const agentDomain = new apigateway.DomainName(this, "AgentCredentialDomain", {
      certificate,
      domainName: props.agentDomainName,
      endpointType: apigateway.EndpointType.REGIONAL,
      mapping: agentApi,
      securityPolicy: apigateway.SecurityPolicy.TLS_1_2,
    });
    new route53.ARecord(this, "AgentCredentialAlias", {
      recordName: props.agentDomainName,
      target: route53.RecordTarget.fromAlias(new route53targets.ApiGatewayDomain(agentDomain)),
      zone: hostedZone,
    });

    const api = new apigatewayv2.HttpApi(this, "HumanApi", {
      apiName: "warehouse-vpc-development-human-api",
      createDefaultStage: true,
    });
    const apiIntegration = new HttpLambdaIntegration("HumanApiIntegration", humanApi);
    api.addRoutes({ path: "/api/v1", methods: [apigatewayv2.HttpMethod.ANY], integration: apiIntegration });
    api.addRoutes({ path: "/api/v1/{proxy+}", methods: [apigatewayv2.HttpMethod.ANY], integration: apiIntegration });

    const requestRule = new iot.CfnTopicRule(this, "AgentRequestRule", {
      topicRulePayload: {
        actions: [{ lambda: { functionArn: agentIngress.functionArn } }],
        awsIotSqlVersion: "2016-03-23",
        ruleDisabled: false,
        sql: "SELECT encode(*, 'base64') AS request_base64, principal() AS certificate_principal, topic() AS mqtt_topic FROM 'warehouse-vpc/v1/+/requests'",
      },
    });
    agentIngress.addPermission("AllowIotInvoke", {
      action: "lambda:InvokeFunction",
      principal: new iam.ServicePrincipal("iot.amazonaws.com"),
      sourceAccount: this.account,
      sourceArn: requestRule.attrArn,
    });

    const webBucket = new s3.Bucket(this, "WebBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      bucketName: `warehouse-vpc-development-web-${this.account}-${this.region}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: RemovalPolicy.DESTROY,
      versioned: true,
    });
    const accessLogBucket = new s3.Bucket(this, "AdministrationAccessLogBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      bucketName: `warehouse-vpc-development-logs-${this.account}-${this.region}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      lifecycleRules: [{ expiration: Duration.days(14) }],
      objectOwnership: s3.ObjectOwnership.OBJECT_WRITER,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    const apiDomain = Fn.select(2, Fn.split("/", api.apiEndpoint));
    const distribution = new cloudfront.Distribution(this, "AdministrationDistribution", {
      additionalBehaviors: {
        "/api/v1/*": {
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          origin: new origins.HttpOrigin(apiDomain, { protocolPolicy: cloudfront.OriginProtocolPolicy.HTTPS_ONLY }),
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
        },
      },
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(webBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      defaultRootObject: "index.html",
      certificate,
      domainNames: [props.administrationDomainName],
      enableLogging: true,
      logBucket: accessLogBucket,
      minimumProtocolVersion: cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
    });
    new route53.ARecord(this, "AdministrationAliasIpv4", {
      recordName: props.administrationDomainName,
      target: route53.RecordTarget.fromAlias(new route53targets.CloudFrontTarget(distribution)),
      zone: hostedZone,
    });
    new route53.AaaaRecord(this, "AdministrationAliasIpv6", {
      recordName: props.administrationDomainName,
      target: route53.RecordTarget.fromAlias(new route53targets.CloudFrontTarget(distribution)),
      zone: hostedZone,
    });

    new CfnOutput(this, "AdministrationUrl", { value: `https://${props.administrationDomainName}` });
    new CfnOutput(this, "AgentCredentialUrl", { value: `https://${props.agentDomainName}` });
    new CfnOutput(this, "AgentCredentialProviderEndpoint", { value: props.iotCredentialProviderEndpoint });
    new CfnOutput(this, "AgentCredentialRoleAliasName", { value: agentCredentialRoleAlias.ref });
    new CfnOutput(this, "AdministrationDistributionId", { value: distribution.distributionId });
    new CfnOutput(this, "AdministrationAccessLogBucketName", { value: accessLogBucket.bucketName });
    new CfnOutput(this, "DatabaseMigrationFunction", { value: migration.functionName });
    new CfnOutput(this, "EvidenceBucketName", { value: evidence.bucket.bucketName });
    new CfnOutput(this, "HumanUserPoolId", { value: identity.userPool.userPoolId });
    new CfnOutput(this, "HumanUserPoolClientId", { value: identity.userPoolClient.userPoolClientId });
    new CfnOutput(this, "TenantBootstrapFunctionName", { value: tenantBootstrap.functionName });
    new CfnOutput(this, "WebBucketName", { value: webBucket.bucketName });
  }
}
