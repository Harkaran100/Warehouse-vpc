import {
  Duration,
  RemovalPolicy,
  aws_kms as kms,
  aws_s3 as s3,
} from "aws-cdk-lib";
import { Construct } from "constructs";

import type { PlatformEnvironment } from "./platform-observability.js";

export interface EvidenceStorageProps {
  readonly bucketName?: string;
  readonly environment: PlatformEnvironment;
}

/** Private, versioned and lifecycle-bounded storage for triggered evidence only. */
export class EvidenceStorage extends Construct {
  public readonly bucket: s3.Bucket;
  public readonly encryptionKey: kms.Key;

  public constructor(scope: Construct, id: string, props: EvidenceStorageProps) {
    super(scope, id);

    const statefulRemoval =
      props.environment === "pilot" ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY;

    this.encryptionKey = new kms.Key(this, "EvidenceKey", {
      alias: `alias/warehouse-vpc-${props.environment}-evidence`,
      description: `Warehouse VPC ${props.environment} evidence encryption`,
      enableKeyRotation: true,
      removalPolicy: statefulRemoval,
      pendingWindow: Duration.days(7),
    });

    this.bucket = new s3.Bucket(this, "EvidenceBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      bucketKeyEnabled: true,
      bucketName: props.bucketName,
      encryption: s3.BucketEncryption.KMS,
      encryptionKey: this.encryptionKey,
      enforceSSL: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      publicReadAccess: false,
      removalPolicy: statefulRemoval,
      versioned: true,
      lifecycleRules: [
        {
          id: "ExpireEvidenceBytes",
          enabled: true,
          prefix: "evidence/v1/",
          expiration: Duration.days(30),
          noncurrentVersionExpiration: Duration.days(30),
          abortIncompleteMultipartUploadAfter: Duration.days(1),
        },
        {
          id: "RemoveExpiredDeleteMarkers",
          enabled: true,
          prefix: "evidence/v1/",
          expiredObjectDeleteMarker: true,
        },
      ],
    });
  }
}
