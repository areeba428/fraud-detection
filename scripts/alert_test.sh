#!/usr/bin/env bash
# Real alert test: scale the API Deployment to 0, wait until Prometheus fires
# FraudApiNoReadyPods, scale back, wait until the alert clears. Prints a timeline.
#
# Usage:  scripts/alert_test.sh
# Env:    NAMESPACE (fraud-detection), DEPLOYMENT (fraud-api), RESTORE_REPLICAS (3),
#         MINIKUBE_PROFILE (fraud-detection), PROM_URL (http://<minikube ip>:30090),
#         BASE_URL (http://<minikube ip>:30080), TIMEOUT_S (300 per wait)
#
# The API is DOWN between the scale-down and the restore (about 2 min). An EXIT trap
# restores the replicas even if the script is interrupted. The HPA does not act on a
# Deployment scaled to 0 (scaling is disabled until replicas > 0 again).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
NAMESPACE="${NAMESPACE:-fraud-detection}"
DEPLOYMENT="${DEPLOYMENT:-fraud-api}"
RESTORE="${RESTORE_REPLICAS:-3}"
PROFILE="${MINIKUBE_PROFILE:-fraud-detection}"
IP="$(minikube -p "$PROFILE" ip)"
PROM_URL="${PROM_URL:-http://$IP:30090}"
BASE_URL="${BASE_URL:-http://$IP:30080}"
TIMEOUT="${TIMEOUT_S:-300}"
ALERT="FraudApiNoReadyPods"
K="kubectl -n $NAMESPACE"

ts() { date -u '+%H:%M:%S'; }
state() {  # current state of $ALERT: inactive | pending | firing
  curl -sf -m 5 "$PROM_URL/api/v1/alerts" | python3 -c '
import json, sys
alerts = [a for a in json.load(sys.stdin)["data"]["alerts"] if a["labels"]["alertname"] == sys.argv[1]]
print(alerts[0]["state"] if alerts else "inactive")' "$ALERT"
}
wait_state() {  # wait_state WANT: poll every 10 s, print changes
  local want="$1" start=$SECONDS last="" now
  while :; do
    now="$(state)"
    if [[ "$now" != "$last" ]]; then
      local ready; ready="$($K get deploy "$DEPLOYMENT" -o jsonpath='{.status.readyReplicas}')"
      echo "[$(ts)] +$(( SECONDS - T0 ))s  $ALERT: $now   (ready replicas: ${ready:-0})"
      last="$now"
    fi
    [[ "$now" == "$want" ]] && return 0
    (( SECONDS - start > TIMEOUT )) && { echo "timed out waiting for $ALERT=$want" >&2; return 1; }
    sleep 10
  done
}
restore() { $K scale deploy "$DEPLOYMENT" --replicas="$RESTORE" >/dev/null 2>&1 || true; }

[[ "$(state)" == "inactive" ]] || { echo "$ALERT is not inactive before the test" >&2; exit 1; }
BEFORE="$($K get deploy "$DEPLOYMENT" -o jsonpath='{.spec.replicas}')"
echo "[$(ts)] before: $BEFORE replicas, $ALERT inactive, $(curl -sf -m 3 "$BASE_URL/ready")"
trap restore EXIT

T0=$SECONDS
echo "[$(ts)] +0s  kubectl scale deploy/$DEPLOYMENT --replicas=0"
$K scale deploy "$DEPLOYMENT" --replicas=0
wait_state firing
CODE="$(curl -s -m 3 -o /dev/null -w '%{http_code}' "$BASE_URL/ready" || true)"
echo "[$(ts)] +$(( SECONDS - T0 ))s  API /ready while down: HTTP $CODE$([[ "$CODE" == 000 ]] && echo ' (no connection: the Service has no endpoints)')"

echo "[$(ts)] +$(( SECONDS - T0 ))s  kubectl scale deploy/$DEPLOYMENT --replicas=$RESTORE"
$K scale deploy "$DEPLOYMENT" --replicas="$RESTORE"
$K rollout status deploy/"$DEPLOYMENT" --timeout=300s
echo "[$(ts)] +$(( SECONDS - T0 ))s  $($K get deploy "$DEPLOYMENT" --no-headers)"
wait_state inactive
trap - EXIT
echo "[$(ts)] +$(( SECONDS - T0 ))s  API: $(curl -sf -m 3 "$BASE_URL/ready")"
echo "ALERT TEST PASSED: $ALERT fired with 0 ready pods and cleared after the restore"
