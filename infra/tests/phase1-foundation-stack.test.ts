import assert from "node:assert/strict";
import test from "node:test";

import { App } from "aws-cdk-lib";
import { Template } from "aws-cdk-lib/assertions";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";

test("the scaffold synthesizes without prematurely provisioning resources", () => {
  const app = new App();
  const stack = new Phase1FoundationStack(app, "ScaffoldTest");
  const template = Template.fromStack(stack);

  assert.equal(stack.stackName, "ScaffoldTest");
  template.resourceCountIs("AWS::EC2::NatGateway", 0);
  template.resourceCountIs("AWS::RDS::DBCluster", 0);
});
