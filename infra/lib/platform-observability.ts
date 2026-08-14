import {
  Duration,
  RemovalPolicy,
  aws_cloudwatch as cloudwatch,
  aws_cloudwatch_actions as cloudwatchActions,
  aws_logs as logs,
  aws_sns as sns,
  aws_sns_subscriptions as subscriptions,
} from "aws-cdk-lib";
import { Construct } from "constructs";

export type PlatformEnvironment = "development" | "test" | "pilot";

export interface PlatformObservabilityProps {
  readonly environment: PlatformEnvironment;
  readonly operationalEmail?: string;
}

const METRIC_NAMESPACE = "WarehouseVPC/Platform";
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function retentionFor(environment: PlatformEnvironment): logs.RetentionDays {
  return environment === "pilot" ? logs.RetentionDays.ONE_MONTH : logs.RetentionDays.TWO_WEEKS;
}

/** Lean CloudWatch and operational-email resources; never a customer notification path. */
export class PlatformObservability extends Construct {
  public readonly alarmTopic: sns.Topic;
  public readonly alarms: readonly cloudwatch.Alarm[];
  public readonly applicationLogGroup: logs.LogGroup;
  public readonly lambdaLogGroup: logs.LogGroup;

  public constructor(scope: Construct, id: string, props: PlatformObservabilityProps) {
    super(scope, id);

    if (props.operationalEmail !== undefined && !EMAIL_PATTERN.test(props.operationalEmail)) {
      throw new Error("operationalEmail must be a valid founder/developer email address");
    }

    const retention = retentionFor(props.environment);
    this.applicationLogGroup = new logs.LogGroup(this, "ApplicationLogs", {
      logGroupName: `/warehouse-vpc/${props.environment}/application`,
      retention,
      removalPolicy: RemovalPolicy.DESTROY,
    });
    this.lambdaLogGroup = new logs.LogGroup(this, "LambdaLogs", {
      logGroupName: `/warehouse-vpc/${props.environment}/lambda`,
      retention,
      removalPolicy: RemovalPolicy.DESTROY,
    });

    this.alarmTopic = new sns.Topic(this, "OperationalAlarmTopic", {
      displayName: `Warehouse VPC ${props.environment} platform operations`,
    });
    if (props.operationalEmail !== undefined) {
      this.alarmTopic.addSubscription(
        new subscriptions.EmailSubscription(props.operationalEmail),
      );
    }

    const alarmInputs = [
      {
        id: "ApiErrors",
        metricName: "ApiErrorCount",
        service: "api",
        threshold: 5,
        evaluationPeriods: 1,
      },
      {
        id: "OutboxQuarantine",
        metricName: "OutboxQuarantineCount",
        service: "sync",
        threshold: 1,
        evaluationPeriods: 1,
      },
      {
        id: "EvidenceVerificationFailure",
        metricName: "EvidenceVerificationFailureCount",
        service: "evidence",
        threshold: 1,
        evaluationPeriods: 1,
      },
    ] as const;

    this.alarms = alarmInputs.map((input) => {
      const metric = new cloudwatch.Metric({
        namespace: METRIC_NAMESPACE,
        metricName: input.metricName,
        dimensionsMap: { environment: props.environment, service: input.service },
        period: Duration.minutes(5),
        statistic: "sum",
      });
      const alarm = new cloudwatch.Alarm(this, `${input.id}Alarm`, {
        metric,
        threshold: input.threshold,
        evaluationPeriods: input.evaluationPeriods,
        comparisonOperator:
          cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
        alarmDescription: `${input.metricName} requires founder/developer investigation`,
      });
      alarm.addAlarmAction(new cloudwatchActions.SnsAction(this.alarmTopic));
      return alarm;
    });

    const dashboard = new cloudwatch.Dashboard(this, "PlatformDashboard", {
      dashboardName: `warehouse-vpc-${props.environment}-platform`,
    });
    dashboard.addWidgets(
      new cloudwatch.GraphWidget({
        title: "Actionable platform failures",
        left: alarmInputs.map(
          (input) =>
            new cloudwatch.Metric({
              namespace: METRIC_NAMESPACE,
              metricName: input.metricName,
              dimensionsMap: { environment: props.environment, service: input.service },
              period: Duration.minutes(5),
              statistic: "sum",
            }),
        ),
      }),
    );
  }
}
