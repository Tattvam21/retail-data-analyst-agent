#!/usr/bin/env bash
# Create the cheap, always-on parts on AWS: a cost alert, the audit log table and the image storage.
# Run once, after "aws login". If something already exists, the script stops there.
set -euo pipefail
export AWS_PAGER=""

NAME=retail-agent
TAGS="Key=project,Value=$NAME"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
: "${ALERT_EMAIL:?Set ALERT_EMAIL to the address that gets the cost alert}"

# An email when this month's use passes 10 dollars. Credits are not taken off,
# so the alert also works while credits are paying.
aws budgets create-budget --region us-east-1 --account-id "$ACCOUNT" \
  --budget '{"BudgetName": "'$NAME'", "BudgetType": "COST", "TimeUnit": "MONTHLY",
             "BudgetLimit": {"Amount": "10", "Unit": "USD"},
             "CostTypes": {"IncludeCredit": false, "IncludeRefund": false}}' \
  --notifications-with-subscribers '[{
      "Notification": {"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN",
                       "Threshold": 100, "ThresholdType": "PERCENTAGE"},
      "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "'"$ALERT_EMAIL"'"}]}]'
echo "Cost alert created"

# The audit log. Entries are grouped by day. We pay only for entries saved and read.
aws dynamodb create-table --table-name $NAME-audit-log --billing-mode PAY_PER_REQUEST \
  --attribute-definitions AttributeName=day,AttributeType=S AttributeName=entry_id,AttributeType=S \
  --key-schema AttributeName=day,KeyType=HASH AttributeName=entry_id,KeyType=RANGE \
  --tags $TAGS --query TableDescription.TableName --output text
aws dynamodb wait table-exists --table-name $NAME-audit-log

# Private storage for the two Docker images. A version can never be replaced by another one,
# and AWS checks every upload for known security problems.
for part in api ui; do
  aws ecr create-repository --repository-name $NAME-$part --image-tag-mutability IMMUTABLE \
    --image-scanning-configuration scanOnPush=true --tags $TAGS \
    --query repository.repositoryName --output text
done
