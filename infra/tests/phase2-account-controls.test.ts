import assert from "node:assert/strict";
import test from "node:test";

import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";

const REQUIRED_TAGS = {
  "warehouse-vpc:environment": "development",
  "warehouse-vpc:owner": "warehouse-vpc",
  "warehouse-vpc:phase": "phase-2",
} as const;

type SynthesizedResource = {
  readonly Type: string;
  readonly Properties?: {
    readonly Tags?: readonly { readonly Key?: string; readonly Value?: string }[];
    readonly UserPoolTags?: Readonly<Record<string, string>>;
  };
};

const TAG_ARRAY_RESOURCE_TYPES = [
  "AWS::Logs::LogGroup",
  "AWS::SNS::Topic",
  "AWS::CloudWatch::Alarm",
  "AWS::CloudWatch::Dashboard",
  "AWS::KMS::Key",
  "AWS::S3::Bucket",
] as const;

test("P2 account controls tag taggable development resources without private account facts", () => {
  const template = Template.fromStack(
    new Phase1FoundationStack(new App(), "Phase2AccountControls", {
      environmentMode: "development",
    }),
  );
  const resources = template.toJSON().Resources as Record<string, SynthesizedResource>;
  for (const resourceType of TAG_ARRAY_RESOURCE_TYPES) {
    const taggedResources = Object.entries(resources).filter(([, resource]) => resource.Type === resourceType);
    assert.ok(taggedResources.length > 0, `the development stack must expose ${resourceType}`);
    for (const [logicalId, resource] of taggedResources) {
      const tags = new Map(
        (resource.Properties?.Tags ?? []).map((tag) => [tag.Key, tag.Value]),
      );
      for (const [key, value] of Object.entries(REQUIRED_TAGS)) {
        assert.equal(tags.get(key), value, `${logicalId} must retain ${key}`);
      }
    }
  }

  const userPools = Object.entries(resources).filter(
    ([, resource]) => resource.Type === "AWS::Cognito::UserPool",
  );
  assert.ok(userPools.length > 0, "the development stack must expose an AWS::Cognito::UserPool");
  for (const [logicalId, resource] of userPools) {
    const tags = resource.Properties?.UserPoolTags ?? {};
    for (const [key, value] of Object.entries(REQUIRED_TAGS)) {
      assert.equal(tags[key], value, `${logicalId} must retain ${key}`);
    }
  }
});
