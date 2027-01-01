#!/usr/bin/env bash
# Put the app's three secrets in AWS Secrets Manager. Run it yourself: what you type is not shown.
# Run it again to change them.
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_PAGER=""

save() {  # The value comes through a pipe, so it never appears in a command or in the history.
  if aws secretsmanager describe-secret --secret-id "$1" >/dev/null 2>&1; then
    aws secretsmanager put-secret-value --secret-id "$1" --secret-string file:///dev/stdin >/dev/null
  else
    aws secretsmanager create-secret --name "$1" --secret-string file:///dev/stdin \
      --tags Key=project,Value=retail-agent >/dev/null
  fi
  echo "Saved $1"
}

GEMINI_KEY=$(sed -n 's/^GOOGLE_API_KEY=//p' .env | tail -1 | tr -d "\"' \r")
[ -n "$GEMINI_KEY" ] || { echo "No GOOGLE_API_KEY found in .env" >&2; exit 1; }

echo "Choose a password for the web page, 12 characters or more. Nothing shows while you type."
while true; do
  read -rsp "Password: " PASSWORD; echo
  if [ ${#PASSWORD} -lt 12 ]; then
    echo "That was ${#PASSWORD} characters. It needs 12 or more, please try again."
    continue
  fi
  read -rsp "Type it again: " AGAIN; echo
  [ "$PASSWORD" = "$AGAIN" ] && break
  echo "The two are different, please try again."
done

printf %s "$GEMINI_KEY" | save retail-agent/gemini-key
printf %s "$PASSWORD" | save retail-agent/page-password
# Only the web page and the API use this one, so it is random and nobody needs to know it.
openssl rand -hex 32 | tr -d '\n' | save retail-agent/access-key
echo "All three secrets are saved."
