import {
  Fn,
  RemovalPolicy,
  Stack,
  aws_apigatewayv2 as apigatewayv2,
  aws_cloudfront as cloudfront,
  aws_cloudfront_origins as origins,
  aws_lambda as lambda,
  aws_s3 as s3,
  aws_s3_deployment as s3deploy,
} from "aws-cdk-lib";
import { HttpLambdaIntegration } from "aws-cdk-lib/aws-apigatewayv2-integrations";
import { Construct } from "constructs";

import { HumanIdentity } from "./human-identity.js";
import type { PlatformEnvironment } from "./platform-observability.js";

export interface HumanAdministrationDeliveryProps {
  readonly environment: PlatformEnvironment;
  readonly humanApiFunctionArn: string;
  /** Absolute or deployment-relative path to the prebuilt Next static export. */
  readonly webAssetPath: string;
  readonly identity: HumanIdentity;
}

/** Private static administration delivery with same-origin authenticated API routing. */
export class HumanAdministrationDelivery extends Construct {
  public readonly distribution: cloudfront.Distribution;
  public readonly webBucket: s3.Bucket;

  public constructor(scope: Construct, id: string, props: HumanAdministrationDeliveryProps) {
    super(scope, id);

    const retain = props.environment === "pilot";
    this.webBucket = new s3.Bucket(this, "WebBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      publicReadAccess: false,
      removalPolicy: retain ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY,
      autoDeleteObjects: !retain,
      versioned: true,
    });

    const handler = lambda.Function.fromFunctionArn(
      this,
      "HumanApiHandler",
      props.humanApiFunctionArn,
    );
    const api = new apigatewayv2.HttpApi(this, "HumanApi", {
      apiName: `warehouse-vpc-${props.environment}-human-api`,
      createDefaultStage: true,
    });
    const integration = new HttpLambdaIntegration("HumanApiIntegration", handler);
    api.addRoutes({
      path: "/api/v1",
      methods: [apigatewayv2.HttpMethod.ANY],
      integration,
    });
    api.addRoutes({
      path: "/api/v1/{proxy+}",
      methods: [apigatewayv2.HttpMethod.ANY],
      integration,
    });

    const apiOriginDomain = Fn.select(2, Fn.split("/", api.apiEndpoint));
    this.distribution = new cloudfront.Distribution(this, "Distribution", {
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(this.webBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      },
      additionalBehaviors: {
        "/api/v1/*": {
          origin: new origins.HttpOrigin(apiOriginDomain, {
            protocolPolicy: cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
          }),
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
        },
      },
      defaultRootObject: "index.html",
      enableLogging: true,
      minimumProtocolVersion: cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
    });

    new s3deploy.BucketDeployment(this, "DeployStaticAdministration", {
      destinationBucket: this.webBucket,
      distribution: this.distribution,
      distributionPaths: ["/*"],
      prune: true,
      sources: [
        s3deploy.Source.asset(props.webAssetPath),
        s3deploy.Source.jsonData("runtime-config.json", {
          clientId: props.identity.userPoolClient.userPoolClientId,
          region: Stack.of(this).region,
          userPoolId: props.identity.userPool.userPoolId,
        }),
      ],
      retainOnDelete: retain,
    });
  }
}
