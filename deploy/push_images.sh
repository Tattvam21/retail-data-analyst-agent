#!/usr/bin/env bash
# Build both Docker images from saved code and upload them, unless this version is already there.
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/common.sh

if [ -n "$(git status --porcelain -- . ':!deploy' ':!README.md')" ]; then
  echo "Save your changes to Git first, so the version matches the code." >&2
  exit 1
fi

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$STORE"
push() {
  if [ "$(aws ecr list-images --repository-name $NAME-$1 --query "length(imageIds[?imageTag=='$VERSION'])")" != 0 ]; then
    echo "$NAME-$1:$VERSION is already uploaded"
    return
  fi
  docker build --quiet --platform linux/arm64 --provenance=false --target "$1" -t "$STORE/$NAME-$1:$VERSION" .
  docker push --quiet "$STORE/$NAME-$1:$VERSION"
}
# Both at the same time. "wait" with a number also reports whether that upload failed.
push api & api=$!
push ui & ui=$!
wait $api
wait $ui
echo "Version $VERSION is ready"
