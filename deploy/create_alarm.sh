#!/usr/bin/env bash
# Send an email when the online app writes an error. Run once; it can also be run again safely.
#   ALERT_EMAIL=you@example.com ./deploy/create_alarm.sh
# AWS then sends an email with a link. No alarm arrives until that link is opened.
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/common.sh
: "${ALERT_EMAIL:?Set ALERT_EMAIL to the address that gets the alarm}"

# The phone line: whatever is sent to this topic goes out as an email.
TOPIC=$(aws sns create-topic --name $NAME-alerts --tags Key=project,Value=$NAME --query TopicArn --output text)
if [ "$(aws sns list-subscriptions-by-topic --topic-arn "$TOPIC" --query "length(Subscriptions[?Endpoint=='$ALERT_EMAIL'])")" = 0 ]; then
  aws sns subscribe --topic-arn "$TOPIC" --protocol email --notification-endpoint "$ALERT_EMAIL" >/dev/null
  echo "AWS sent an email to confirm the address"
fi

# The sensors: count the lines that mean something broke. Our code writes APP_ERROR, a crash writes Traceback.
for part in api ui; do
  aws logs create-log-group --log-group-name /$NAME/$part 2>/dev/null || true
  aws logs put-retention-policy --log-group-name /$NAME/$part --retention-in-days 7
  aws logs put-metric-filter --log-group-name /$NAME/$part --filter-name errors --filter-pattern '?APP_ERROR ?Traceback' \
    --metric-transformations metricName=Errors,metricNamespace=$NAME,metricValue=1
done

# The detector: one error in 5 minutes is enough. No lines at all means offline, and that is fine.
aws cloudwatch put-metric-alarm --alarm-name $NAME-errors \
  --alarm-description "The retail agent wrote an error. Look in CloudWatch, log groups /$NAME/api and /$NAME/ui." \
  --namespace $NAME --metric-name Errors --statistic Sum --period 300 --evaluation-periods 1 \
  --threshold 1 --comparison-operator GreaterThanOrEqualToThreshold --treat-missing-data notBreaching \
  --alarm-actions "$TOPIC" --tags Key=project,Value=$NAME
echo "The alarm is ready"
