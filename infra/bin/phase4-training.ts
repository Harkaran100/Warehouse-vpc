#!/usr/bin/env node
import { App } from "aws-cdk-lib";

import { Phase4TrainingStack } from "../lib/phase4-training-stack.js";

const accountId = process.env.WAREHOUSE_VPC_P4_AWS_ACCOUNT_ID;
if (accountId === undefined || !/^[0-9]{12}$/.test(accountId)) {
  throw new Error("WAREHOUSE_VPC_P4_AWS_ACCOUNT_ID must be one exact 12-digit account ID");
}

new Phase4TrainingStack(new App({ analyticsReporting: false }), "WarehouseVpcP4016Training", {
  awsAccountId: accountId,
});
