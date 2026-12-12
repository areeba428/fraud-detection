#!/usr/bin/env bash
# Real traffic for the monitoring stack: replays data/test.csv rows against the API in
# three phases (steady, burst, invalid requests) and logs when each phase ran (UTC), so
# PromQL results and Grafana screenshots can be matched to them.
#
# Usage:  scripts/monitoring_traffic.sh [OUT_DIR]       (default reports/traffic)
# Env:    BASE_URL (default http://<minikube ip>:30080), MINIKUBE_PROFILE (fraud-detection),
#         STEADY_S (300), BURST_S (120), INVALID_S (120), PYTHON (default .venv/bin/python)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PROFILE="${MINIKUBE_PROFILE:-fraud-detection}"
BASE_URL="${BASE_URL:-http://$(minikube -p "$PROFILE" ip):30080}"
PYTHON="${PYTHON:-$([[ -x .venv/bin/python ]] && echo .venv/bin/python || echo python3)}"
OUT="${1:-reports/traffic}"
mkdir -p "$OUT"
LOG="$OUT/phases.txt"
: > "$LOG"

phase() {  # phase NAME ARGS...: one load_test.py run, timestamps logged
  local name="$1"; shift
  local start; start="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "[$start] $name: load_test.py $*" | tee -a "$LOG"
  "$PYTHON" scripts/load_test.py --url "$BASE_URL" --no-keepalive "$@" | tee "$OUT/$name.txt"
  echo "[$(date -u '+%Y-%m-%dT%H:%M:%SZ')] $name done" | tee -a "$LOG"
}

# 1. Steady: 2 clients, the normal case (a new connection per request, so all pods get traffic).
phase steady  -c 2 -d "${STEADY_S:-300}"
# 2. Burst: 8 clients, the API saturates (latency and CPU rise; the HPA may add pods).
phase burst   -c 8 -d "${BURST_S:-120}"
# 3. Invalid: 1 client, every 5th request deliberately invalid (must be 422s).
phase invalid -c 1 -d "${INVALID_S:-120}" --invalid-every 5 --fail-on-error
echo "Traffic phases logged in $LOG"
