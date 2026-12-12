#!/usr/bin/env bash
# Deploy the fraud API and its monitoring (Prometheus + Grafana) to Minikube with Terraform:
# build -> load image -> terraform apply (one root module: app + monitoring).
#
# Usage:  scripts/deploy.sh <image_tag>     e.g. scripts/deploy.sh v1-4392fb1
#         scripts/deploy.sh                 deploy the tag the current commit builds to
# Env:    MINIKUBE_PROFILE (default fraud-detection), IMAGE_NAME (default fraud-api),
#         TF_DIR (default infra/terraform), TF_EXTRA_ARGS (extra args for terraform apply),
#         TF_STATE_PATH (default ~/.local/state/fraud-detection/terraform.tfstate; shared by
#         every checkout on this machine, including the Jenkins workspace),
#         TF_VAR_grafana_admin_password (Grafana admin password; if unset, read from
#         GRAFANA_PASSWORD_FILE, default ~/.config/fraud-detection/grafana-admin-password, mode 600)
#
# 1. If the image does not exist locally, build it with scripts/build_image.sh
#    (only possible when the current checkout builds exactly that tag).
# 2. Read the model version from the image's own label (fraud.model.version).
# 3. minikube image load (no registry yet).
# 4. terraform init, validate, apply -var image_tag -var model_version.
# 5. Smoke test: API /ready, Prometheus /-/ready, Grafana /api/health (URLs from Terraform outputs).
# Exits non-zero on any failure (Jenkins calls this in Phase 6).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PROFILE="${MINIKUBE_PROFILE:-fraud-detection}"
IMAGE_NAME="${IMAGE_NAME:-fraud-api}"
TF_DIR="${TF_DIR:-infra/terraform}"
TF="terraform -chdir=$TF_DIR"
TF_STATE_PATH="${TF_STATE_PATH:-$HOME/.local/state/fraud-detection/terraform.tfstate}"

log() { echo "[deploy $(date '+%H:%M:%S')] $*" >&2; }
die() { log "ERROR: $*"; exit 1; }

# ---- 0. secrets (never in Git) ----------------------------------------------------
GRAFANA_PASSWORD_FILE="${GRAFANA_PASSWORD_FILE:-$HOME/.config/fraud-detection/grafana-admin-password}"
if [[ -z "${TF_VAR_grafana_admin_password:-}" ]]; then
  [[ -f "$GRAFANA_PASSWORD_FILE" ]] || die "Grafana admin password not set. Export TF_VAR_grafana_admin_password, or create the file:
    install -d -m 700 $(dirname "$GRAFANA_PASSWORD_FILE") && (umask 077; openssl rand -base64 24 > $GRAFANA_PASSWORD_FILE)"
  [[ "$(stat -c %a "$GRAFANA_PASSWORD_FILE")" == 600 ]] || die "$GRAFANA_PASSWORD_FILE must be mode 600"
  TF_VAR_grafana_admin_password="$(<"$GRAFANA_PASSWORD_FILE")"
  export TF_VAR_grafana_admin_password
  log "Grafana admin password: from $GRAFANA_PASSWORD_FILE"
fi

# ---- 1. image -------------------------------------------------------------
CURRENT_TAG="$(IMAGE_NAME="$IMAGE_NAME" scripts/build_image.sh --print-tag 2>/dev/null | tail -1)"
TAG="${1:-${CURRENT_TAG#"$IMAGE_NAME":}}"
IMAGE="$IMAGE_NAME:$TAG"
[[ "$TAG" =~ ^v[0-9]+-[0-9a-f]{7,40}(-dirty)?$ ]] || die "invalid image tag '$TAG' (expected v<model_version>-<git sha>)"

if docker image inspect "$IMAGE" >/dev/null 2>&1; then
  log "image $IMAGE exists locally"
elif [[ "$IMAGE" == "$CURRENT_TAG" ]]; then
  log "image $IMAGE not found: building it from the current checkout"
  BUILT="$(IMAGE_NAME="$IMAGE_NAME" scripts/build_image.sh | tail -1)"
  [[ "$BUILT" == "$IMAGE" ]] || die "build produced $BUILT, expected $IMAGE"
else
  die "image $IMAGE not found locally, and the current checkout builds $CURRENT_TAG. Check out the commit for $TAG or deploy $CURRENT_TAG."
fi

MODEL_VERSION="$(docker image inspect "$IMAGE" --format '{{ index .Config.Labels "fraud.model.version" }}')"
[[ "$MODEL_VERSION" =~ ^[0-9]+$ ]] || die "image $IMAGE has no valid fraud.model.version label ('$MODEL_VERSION')"
log "model version (from image label): $MODEL_VERSION"

# ---- 2. load into Minikube ----------------------------------------------------
minikube -p "$PROFILE" status >/dev/null 2>&1 || die "minikube profile '$PROFILE' is not running (minikube start -p $PROFILE)"
log "loading $IMAGE into minikube profile '$PROFILE'"
minikube -p "$PROFILE" image load "$IMAGE"
minikube -p "$PROFILE" image ls | grep -q "$IMAGE_NAME:$TAG" || die "$IMAGE not visible in minikube after load"

# ---- 3. terraform -------------------------------------------------------------
log "terraform init (state: $TF_STATE_PATH)"
mkdir -p "$(dirname "$TF_STATE_PATH")"
$TF init -input=false -no-color -reconfigure -backend-config="path=$TF_STATE_PATH" >/dev/null
log "terraform validate"
$TF validate -no-color
log "terraform apply (image_tag=$TAG, model_version=$MODEL_VERSION)"
# shellcheck disable=SC2086
$TF apply -input=false -auto-approve -no-color \
  -var "image_tag=$TAG" -var "model_version=$MODEL_VERSION" ${TF_EXTRA_ARGS:-}

# ---- 4. smoke test ------------------------------------------------------------
wait_for() {  # wait_for NAME URL: up to 60 s
  for _ in $(seq 1 30); do
    if BODY="$(curl -sf -m 3 "$2")"; then log "$1 ready: $(echo "$BODY" | tr -d '\n' | cut -c1-120)"; return 0; fi
    sleep 2
  done
  die "$1 did not answer at $2"
}
URL="$($TF output -raw service_url)"
PROM_URL="$($TF output -raw prometheus_url)"
GRAFANA_URL="$($TF output -raw grafana_url)"
wait_for "API" "$URL/ready"
wait_for "Prometheus" "$PROM_URL/-/ready"
wait_for "Grafana" "$GRAFANA_URL/api/health"
log "API $URL | Prometheus $PROM_URL | Grafana $GRAFANA_URL (user admin)"
echo "$URL"
