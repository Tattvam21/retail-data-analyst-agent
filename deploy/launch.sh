#!/usr/bin/env bash
# Put the app online. From here it costs about 0.07 dollars an hour, until delete_app.sh is run.
# Needs create_storage.sh, push_images.sh and save_secrets.sh first.
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PAGER=""

NAME=retail-agent
VERSION=${1:-$(git log -1 --format=%h -- . ':!deploy' ':!README.md')}  # The last commit that changed the app.
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=$(aws configure get region)
IMAGES=$ACCOUNT.dkr.ecr.$REGION.amazonaws.com
for part in api ui; do  # Stop early if the version was never uploaded.
  aws ecr describe-images --repository-name $NAME-$part --image-ids imageTag="$VERSION" >/dev/null
done

secret() { aws secretsmanager describe-secret --secret-id "$NAME/$1" --query ARN --output text; }  # Its address, not its value.
GEMINI_KEY=$(secret gemini-key); PAGE_PASSWORD=$(secret page-password); ACCESS_KEY=$(secret access-key)

# --- Roles: permission cards, each with only what it needs ---
make_role() {  # name, which AWS service may use it
  aws iam get-role --role-name "$NAME-$1" >/dev/null 2>&1 && return
  aws iam create-role --role-name "$NAME-$1" --tags Key=project,Value=$NAME --assume-role-policy-document '{
    "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
    "Principal": {"Service": "'"$2"'"}, "Condition": {"StringEquals": {"aws:SourceAccount": "'"$ACCOUNT"'"}}}]}' >/dev/null
}
allow() {  # role, action, resources as a JSON list
  aws iam put-role-policy --role-name "$NAME-$1" --policy-name allowed --policy-document '{
    "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "'"$2"'", "Resource": '"$3"'}]}'
}
MANAGED=arn:aws:iam::aws:policy/service-role
for part in api ui; do  # Used by AWS to start a box: fetch the image and its secrets, write logs.
  make_role $part-start ecs-tasks.amazonaws.com
  aws iam attach-role-policy --role-name $NAME-$part-start --policy-arn $MANAGED/AmazonECSTaskExecutionRolePolicy
done
allow api-start secretsmanager:GetSecretValue "[\"$GEMINI_KEY\", \"$ACCESS_KEY\"]"
allow ui-start secretsmanager:GetSecretValue "[\"$PAGE_PASSWORD\", \"$ACCESS_KEY\"]"
make_role api-run ecs-tasks.amazonaws.com  # Used by our own code: it may add log entries, not read or delete them.
allow api-run dynamodb:PutItem "[\"arn:aws:dynamodb:$REGION:$ACCOUNT:table/$NAME-audit-log\"]"
make_role infrastructure ecs.amazonaws.com  # Used by AWS to build the load balancer and web address.
aws iam attach-role-policy --role-name $NAME-infrastructure --policy-arn $MANAGED/AmazonECSInfrastructureRoleforExpressGatewayServices
# AWS's own role for running boxes. A new account does not have it yet.
aws iam get-role --role-name AWSServiceRoleForECS >/dev/null 2>&1 ||
  aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com >/dev/null
sleep 15  # New roles need a moment before AWS accepts them everywhere.

# --- Boxes ---
start_box() {  # part, port, health page, processor, memory, environment, secrets, other options
  if [ "$(aws ecs describe-services --services $NAME-$1 --query 'services[0].status' --output text)" = ACTIVE ]; then
    echo "$NAME-$1 is already running"  # So the script can be run again after a problem.
    return
  fi
  aws logs create-log-group --log-group-name /$NAME/$1 2>/dev/null || true
  aws logs put-retention-policy --log-group-name /$NAME/$1 --retention-in-days 7
  # One copy only, because the chat memory lives inside the API box.
  aws ecs create-express-gateway-service --service-name $NAME-$1 --health-check-path "$3" \
    --execution-role-arn arn:aws:iam::$ACCOUNT:role/$NAME-$1-start \
    --infrastructure-role-arn arn:aws:iam::$ACCOUNT:role/$NAME-infrastructure \
    --cpu "$4" --memory "$5" --cpu-architecture ARM64 --scaling-target minTaskCount=1,maxTaskCount=1 \
    --tags key=project,value=$NAME "${@:8}" --primary-container '{
      "image": "'"$IMAGES/$NAME-$1:$VERSION"'", "containerPort": '"$2"',
      "awsLogsConfiguration": {"logGroup": "'"/$NAME/$1"'", "logStreamPrefix": "ecs"},
      "environment": '"$6"', "secrets": '"$7"'}' \
    --query service.serviceArn --output text
}
address() {
  aws ecs describe-express-gateway-service --service-arn "arn:aws:ecs:$REGION:$ACCOUNT:service/default/$NAME-$1" \
    --query 'service.activeConfigurations[0].ingressPaths[0].endpoint' --output text | sed 's#^https://##; s#/$##'
}
wait_until_open() {  # address, page
  # Asks a public address book (1.1.1.1). The home router would remember "no such address" if asked too early.
  for _ in $(seq 90); do
    curl -fsS -m 8 --doh-url https://1.1.1.1/dns-query -o /dev/null "https://$1$2" 2>/dev/null && return
    sleep 10
  done
  echo "https://$1$2 did not open in 15 minutes. Look at the service in the ECS console." >&2
  exit 1
}

start_box api 8000 /health 512 1024 \
  '[{"name": "AUDIT_TABLE", "value": "'$NAME-audit-log'"}, {"name": "AWS_DEFAULT_REGION", "value": "'"$REGION"'"}]' \
  '[{"name": "GOOGLE_API_KEY", "valueFrom": "'"$GEMINI_KEY"'"}, {"name": "API_ACCESS_KEY", "valueFrom": "'"$ACCESS_KEY"'"}]' \
  --task-role-arn arn:aws:iam::$ACCOUNT:role/$NAME-api-run
API=$(address api)
wait_until_open "$API" /health
echo "The API is open: https://$API"

# The load balancer hangs up after 60 quiet seconds. The web page waits up to 180 for a slow answer, so match that.
BALANCER=$(aws elbv2 describe-load-balancers \
  --query "LoadBalancers[?starts_with(LoadBalancerName, 'ecs-express-gateway-alb')].LoadBalancerArn | [0]" --output text)
aws elbv2 modify-load-balancer-attributes --load-balancer-arn "$BALANCER" \
  --attributes Key=idle_timeout.timeout_seconds,Value=180 >/dev/null

start_box ui 8501 /_stcore/health 256 512 \
  '[{"name": "API_URL", "value": "https://'"$API"'"}]' \
  '[{"name": "PAGE_PASSWORD", "valueFrom": "'"$PAGE_PASSWORD"'"}, {"name": "API_ACCESS_KEY", "valueFrom": "'"$ACCESS_KEY"'"}]'
PAGE=$(address ui)
wait_until_open "$PAGE" /_stcore/health
echo "The web page is open: https://$PAGE"
