#!/usr/bin/env node
import { App } from "aws-cdk-lib";

import { Phase1FoundationStack } from "../lib/phase1-foundation-stack.js";

const app = new App();

new Phase1FoundationStack(app, "WarehouseVpcPhase1Scaffold");
