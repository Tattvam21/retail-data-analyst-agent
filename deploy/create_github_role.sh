#!/usr/bin/env bash
# Let GitHub Actions deploy without an AWS key. GitHub shows a signed badge, and AWS gives a pass that expires.
# Run once, signed in to both "aws" and "gh".
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/common.sh
REPO=${1:?Give the repository, for example: ./deploy/create_github_role.sh owner/project}
ISSUER=token.actions.githubusercontent.com
ROLE=$NAME-github

# The badge holds the permanent numbers of the owner and the project, so a copied name does not work.
SUBJECT=$(gh api "repos/$REPO/actions/oidc/customization/sub" --jq .sub_claim_prefix):ref:refs/heads/main
case $SUBJECT in repo:*@*/*@*:ref:refs/heads/main) ;; *) echo "Unexpected badge: $SUBJECT" >&2; exit 1 ;; esac

PROVIDER=arn:aws:iam::$ACCOUNT:oidc-provider/$ISSUER
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER" >/dev/null 2>&1 ||
  aws iam create-open-id-connect-provider --url https://$ISSUER --client-id-list sts.amazonaws.com \
    --tags Key=project,Value=$NAME >/dev/null

TRUST='{"Version": "2012-10-17", "Statement": [{
  "Effect": "Allow", "Action": "sts:AssumeRoleWithWebIdentity", "Principal": {"Federated": "'$PROVIDER'"},
  "Condition": {"StringEquals": {"'$ISSUER':aud": "sts.amazonaws.com", "'$ISSUER':sub": "'$SUBJECT'"}}}]}'
if aws iam get-role --role-name $ROLE >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name $ROLE --policy-document "$TRUST"
else
  aws iam create-role --role-name $ROLE --tags Key=project,Value=$NAME --assume-role-policy-document "$TRUST" >/dev/null
fi

SERVICES=arn:aws:ecs:$REGION:$ACCOUNT:service/default/$NAME
aws iam put-role-policy --role-name $ROLE --policy-name allowed --policy-document '{
  "Version": "2012-10-17", "Statement": [
    {"Sid": "SignInToImageStorage", "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
    {"Sid": "UploadOurTwoImages", "Effect": "Allow",
     "Action": ["ecr:ListImages", "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:InitiateLayerUpload",
                "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage"],
     "Resource": ["arn:aws:ecr:'$REGION:$ACCOUNT':repository/'$NAME'-api", "arn:aws:ecr:'$REGION:$ACCOUNT':repository/'$NAME'-ui"]},
    {"Sid": "UpdateOurTwoBoxes", "Effect": "Allow",
     "Action": ["ecs:DescribeServices", "ecs:DescribeExpressGatewayService", "ecs:UpdateExpressGatewayService"],
     "Resource": ["'$SERVICES'-api", "'$SERVICES'-ui"]},
    {"Sid": "SaveTheNewSettingsOfOurTwoBoxes", "Effect": "Allow", "Action": "ecs:RegisterTaskDefinition",
     "Resource": ["arn:aws:ecs:'$REGION:$ACCOUNT':task-definition/default-'$NAME'-api:*",
                  "arn:aws:ecs:'$REGION:$ACCOUNT':task-definition/default-'$NAME'-ui:*"]},
    {"Sid": "KeepTheSameRolesOnTheBoxes", "Effect": "Allow", "Action": "iam:PassRole",
     "Resource": ["arn:aws:iam::'$ACCOUNT':role/'$NAME'-api-start", "arn:aws:iam::'$ACCOUNT':role/'$NAME'-api-run",
                  "arn:aws:iam::'$ACCOUNT':role/'$NAME'-ui-start"],
     "Condition": {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}}]}'

# Not passwords, but kept as secrets so the public logs do not show the account number.
gh secret set AWS_ROLE --repo "$REPO" --body "arn:aws:iam::$ACCOUNT:role/$ROLE"
gh variable set AWS_REGION --repo "$REPO" --body "$REGION"
echo "GitHub may now deploy from: $SUBJECT"
