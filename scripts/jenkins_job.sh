#!/usr/bin/env bash
# Create or update the Jenkins job "fraud-detection" from ci/jenkins/fraud-detection.xml,
# so the job is reproducible from code (no hand-made UI configuration).
#
# Usage:  scripts/jenkins_job.sh            create the job, or update its config if it exists
#         scripts/jenkins_job.sh --build    ... and start a build now
# Env:    JENKINS_URL  (default http://localhost:8080)
#         JENKINS_AUTH_FILE (default ~/.config/fraud-detection/jenkins-auth, one line
#                      "user:api-token", mode 600; never committed)
#
# Touches only this one job; other jobs on the Jenkins server are never read or changed.
# API-token requests are exempt from Jenkins' CSRF crumb, so no crumb is fetched.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JENKINS_URL="${JENKINS_URL:-http://localhost:8080}"
AUTH_FILE="${JENKINS_AUTH_FILE:-$HOME/.config/fraud-detection/jenkins-auth}"
JOB="fraud-detection"
CONFIG="$ROOT/ci/jenkins/$JOB.xml"

[[ -f "$AUTH_FILE" ]] || { echo "ERROR: $AUTH_FILE not found (format user:api-token, chmod 600)" >&2; exit 1; }
[[ "$(stat -c %a "$AUTH_FILE")" == 600 ]] || { echo "ERROR: $AUTH_FILE must be mode 600" >&2; exit 1; }
# curl reads the credentials from a config file on stdin, so the token never appears
# in the process list or in shell traces.
jcurl() { printf 'user = "%s"\n' "$(cat "$AUTH_FILE")" | curl -sS -K - "$@"; }

code="$(jcurl -o /dev/null -w '%{http_code}' "$JENKINS_URL/whoAmI/api/json")"
[[ "$code" == 200 ]] || { echo "ERROR: Jenkins at $JENKINS_URL answered HTTP $code (check the token)" >&2; exit 1; }

code="$(jcurl -o /dev/null -w '%{http_code}' "$JENKINS_URL/job/$JOB/api/json")"
case "$code" in
  200) action="updated"; endpoint="$JENKINS_URL/job/$JOB/config.xml" ;;
  404) action="created"; endpoint="$JENKINS_URL/createItem?name=$JOB" ;;
  *)   echo "ERROR: unexpected HTTP $code looking up job $JOB" >&2; exit 1 ;;
esac
code="$(jcurl -o /dev/stderr -w '%{http_code}' -X POST -H 'Content-Type: application/xml' \
        --data-binary "@$CONFIG" "$endpoint")"
[[ "$code" == 200 ]] || { echo "ERROR: HTTP $code while saving the job" >&2; exit 1; }
echo "Job $JOB $action from ${CONFIG#"$ROOT"/}: $JENKINS_URL/job/$JOB/"

if [[ "${1:-}" == "--build" ]]; then
  code="$(jcurl -o /dev/null -w '%{http_code}' -X POST "$JENKINS_URL/job/$JOB/build")"
  [[ "$code" == 201 ]] || { echo "ERROR: HTTP $code starting a build" >&2; exit 1; }
  echo "Build queued."
fi
