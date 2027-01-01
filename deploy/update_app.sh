#!/usr/bin/env bash
# Move the running app to the newest version. If the app is offline, it stays offline and costs nothing.
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/common.sh

for part in api ui; do
  service=arn:aws:ecs:$REGION:$ACCOUNT:service/default/$NAME-$part
  if [ "$(aws ecs describe-services --services $NAME-$part --query 'services[0].status' --output text)" != ACTIVE ]; then
    echo "$NAME-$part is offline, so there is nothing to update"
    continue
  fi
  # Keep every setting and change only the image.
  container=$(aws ecs describe-express-gateway-service --service-arn "$service" \
    --query 'service.activeConfigurations[0].primaryContainer' --output json |
    python3 -c 'import json, sys; box = json.load(sys.stdin); box["image"] = sys.argv[1]; print(json.dumps(box))' \
      "$STORE/$NAME-$part:$VERSION")
  aws ecs update-express-gateway-service --service-arn "$service" --primary-container "$container" >/dev/null
  echo "$NAME-$part is moving to version $VERSION"
  aws ecs wait services-stable --services $NAME-$part  # AWS keeps the old box until the new one is healthy.
done
