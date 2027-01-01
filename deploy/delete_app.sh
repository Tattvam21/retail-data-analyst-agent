#!/usr/bin/env bash
# Take the app offline and stop the hourly cost.
#   ./deploy/delete_app.sh         removes the running app; keeps the log table, images, secrets and alarm (about 1.25 dollars a month)
#   ./deploy/delete_app.sh --all   also removes those, including every audit log entry. This cannot be undone.
set -euo pipefail
export AWS_PAGER=""
NAME=retail-agent
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=$(aws configure get region)
SERVICES="arn:aws:ecs:$REGION:$ACCOUNT:service/default"

ALL=no; WORD=delete
if [ "${1:-}" = "--all" ]; then ALL=yes; WORD="delete everything"; fi
read -rp "Type '$WORD' to continue: " ANSWER
[ "$ANSWER" = "$WORD" ] || { echo "Nothing was deleted."; exit 1; }

state() { aws ecs describe-services --services "$NAME-$1" --query 'services[0].status' --output text 2>/dev/null || echo None; }

for part in ui api; do
  case $(state $part) in None|INACTIVE) ;; *)
    aws ecs delete-express-gateway-service --service-arn "$SERVICES/$NAME-$part" >/dev/null
    echo "Deleting $NAME-$part" ;;
  esac
done
# The roles are needed until AWS has removed the load balancer, so wait for that first.
for part in ui api; do
  for _ in $(seq 60); do
    case $(state $part) in None|INACTIVE) break ;; esac
    sleep 10
  done
done

for role in api-start api-run ui-start infrastructure; do
  aws iam get-role --role-name $NAME-$role >/dev/null 2>&1 || continue
  for policy in $(aws iam list-role-policies --role-name $NAME-$role --query PolicyNames --output text); do
    aws iam delete-role-policy --role-name $NAME-$role --policy-name "$policy"
  done
  for policy in $(aws iam list-attached-role-policies --role-name $NAME-$role --query 'AttachedPolicies[].PolicyArn' --output text); do
    aws iam detach-role-policy --role-name $NAME-$role --policy-arn "$policy"
  done
  aws iam delete-role --role-name $NAME-$role
done

if [ $ALL = yes ]; then
  aws cloudwatch delete-alarms --alarm-names $NAME-errors || true
  aws sns delete-topic --topic-arn "arn:aws:sns:$REGION:$ACCOUNT:$NAME-alerts" || true
  for part in api ui; do aws logs delete-log-group --log-group-name /$NAME/$part || true; done
  aws dynamodb delete-table --table-name $NAME-audit-log >/dev/null || true
  for part in api ui; do aws ecr delete-repository --repository-name $NAME-$part --force >/dev/null || true; done
  for secret in gemini-key page-password access-key; do
    aws secretsmanager delete-secret --secret-id $NAME/$secret --force-delete-without-recovery >/dev/null || true
  done
  aws iam delete-role-policy --role-name $NAME-github --policy-name allowed || true  # GitHub loses its access.
  aws iam delete-role --role-name $NAME-github || true
fi

echo "What is left that costs money by the hour (all should be 0):"
echo "  running boxes:  $(aws ecs list-tasks --query 'length(taskArns)')"
echo "  load balancers: $(aws elbv2 describe-load-balancers --query 'length(LoadBalancers)')"
echo "  public addresses: $(aws ec2 describe-network-interfaces --query 'length(NetworkInterfaces[?Association.PublicIp])')"
