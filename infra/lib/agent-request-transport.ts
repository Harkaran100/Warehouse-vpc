import {
  Aws,
  aws_iot as iot,
  aws_lambda as lambda,
} from "aws-cdk-lib";
import { Construct } from "constructs";

const AGENT_REQUEST_RULE_SQL =
  "SELECT principal() AS certificate_principal, topic() AS mqtt_topic, * " +
  "FROM 'warehouse-vpc/v1/+/requests'";

export interface AgentRequestTransportProps {
  /**
   * ARN of the packaged Python ingress Lambda. The deployment pipeline owns
   * that artifact; this construct owns only the IoT trust binding.
   */
  readonly ingressFunctionArn: string;
}

/** Bind the one broker-enriched IoT request rule to the authenticated ingress. */
export class AgentRequestTransport extends Construct {
  public readonly rule: iot.CfnTopicRule;

  public constructor(scope: Construct, id: string, props: AgentRequestTransportProps) {
    super(scope, id);

    this.rule = new iot.CfnTopicRule(this, "AgentRequestRule", {
      topicRulePayload: {
        actions: [{ lambda: { functionArn: props.ingressFunctionArn } }],
        awsIotSqlVersion: "2016-03-23",
        ruleDisabled: false,
        sql: AGENT_REQUEST_RULE_SQL,
      },
      ruleName: `warehouseVpcAgentRequest${this.node.addr.slice(-12)}`,
    });

    new lambda.CfnPermission(this, "AllowOnlyThisRule", {
      action: "lambda:InvokeFunction",
      functionName: props.ingressFunctionArn,
      principal: "iot.amazonaws.com",
      sourceAccount: Aws.ACCOUNT_ID,
      sourceArn: this.rule.attrArn,
    });
  }
}
