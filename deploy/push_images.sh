#!/usr/bin/env bash
# Build both Docker images from saved code and upload them. The version is the Git commit.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -n "$(git status --porcelain -- . ':!deploy' ':!README.md')" ]; then
  echo "Save your changes to Git first, so the version matches the code." >&2
  exit 1
fi
VERSION=$(git rev-parse --short HEAD)
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
STORE=$ACCOUNT.dkr.ecr.$(aws configure get region).amazonaws.com

aws ecr get-login-password | docker login --username AWS --password-stdin "$STORE"
push() {
  docker build --quiet --platform linux/arm64 --provenance=false --target "$1" -t "$STORE/retail-agent-$1:$VERSION" .
  docker push --quiet "$STORE/retail-agent-$1:$VERSION"
}
# Both at the same time. "wait" with a number also reports whether that upload failed.
push api & api=$!
push ui & ui=$!
wait $api
wait $ui
echo "Uploaded version $VERSION"
