#!/usr/bin/env bash
# Build the API image, tagged fraud-api:v<model_version>-<git short SHA>.
#
# Usage:  scripts/build_image.sh              build; the image tag is the last line printed
#         scripts/build_image.sh --print-tag  only print the tag that would be built
# Env:    IMAGE_NAME (default: fraud-api)
#
# The tag gets a "-dirty" suffix if files that go into the image have
# uncommitted changes: a commit SHA must never label code that is not in it.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

IMAGE_NAME="${IMAGE_NAME:-fraud-api}"
INFO="model_artifacts/model_info.json"
IMAGE_INPUTS=(app fraud_detection requirements-api.txt docker .dockerignore)

if [[ ! -f "$INFO" ]]; then
  echo "ERROR: $INFO not found. Run: python scripts/export_model.py" >&2
  exit 1
fi
SAMPLE="app/static/sample_transactions.json"
if [[ ! -f "$SAMPLE" ]]; then
  echo "ERROR: $SAMPLE not found (the web UI's sample of the test set). Run: python scripts/make_ui_sample.py" >&2
  exit 1
fi
MODEL_VERSION="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' "$INFO")"

if ! GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null)"; then
  echo "ERROR: no git commit found; commit your code first (the tag needs a commit SHA)" >&2
  exit 1
fi
if [[ -n "$(git status --porcelain -- "${IMAGE_INPUTS[@]}")" ]]; then
  echo "WARNING: uncommitted changes in image inputs; tagging as -dirty:" >&2
  git status --porcelain -- "${IMAGE_INPUTS[@]}" >&2
  GIT_SHA="${GIT_SHA}-dirty"
fi

TAG="${IMAGE_NAME}:v${MODEL_VERSION}-${GIT_SHA}"
if [[ "${1:-}" == "--print-tag" ]]; then
  echo "$TAG"
  exit 0
fi

echo "Building $TAG (model v$MODEL_VERSION, commit $GIT_SHA)" >&2
docker build \
  --file docker/Dockerfile \
  --build-arg MODEL_VERSION="$MODEL_VERSION" \
  --build-arg GIT_SHA="$GIT_SHA" \
  --tag "$TAG" \
  . >&2
echo "$TAG"
