# syntax=docker/dockerfile:1
# Fraud detection API image. Build with scripts/build_image.sh (sets tag + labels).
#
# Base image = the dev venv's exact Python (3.12.3), pinned by digest so a
# re-published tag can never change what we build on.
ARG PYTHON_IMAGE=python:3.12.3-slim@sha256:afc139a0a640942491ec481ad8dda10f2c5b753f5c969393b12480155fe15a63

# ---------- stage 1: install dependencies into a venv ----------
FROM ${PYTHON_IMAGE} AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements-api.txt /tmp/requirements-api.txt
# All packages ship as wheels, so no compiler is needed. Afterwards remove
# what is never used at runtime: pip itself and the libraries' own test suites
# (folders named "tests" only; e.g. numpy.testing IS imported at runtime).
RUN /opt/venv/bin/pip install -r /tmp/requirements-api.txt \
 && /opt/venv/bin/pip uninstall -y pip \
 && find /opt/venv -depth -type d -name tests -path "*site-packages/*/*" -exec rm -rf {} +

# ---------- stage 2: runtime image (no build leftovers) ----------
FROM ${PYTHON_IMAGE}

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MODEL_PATH=/app/model_artifacts \
    DECISION_THRESHOLD=0.5 \
    MAX_BATCH_SIZE=1000 \
    MODEL_N_JOBS=1 \
    LOG_LEVEL=INFO

# Numeric UID so Kubernetes' runAsNonRoot can verify it without /etc/passwd.
RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
# Order = least to most frequently changed, for layer caching. Files stay owned
# by root: the app user can read but not modify its code or model.
COPY model_artifacts/ model_artifacts/
COPY fraud_detection/ fraud_detection/
COPY app/ app/
# Pre-compile our code (the non-root user cannot write __pycache__ at runtime).
RUN python -m compileall -q app fraud_detection

# Build-time smoke test: import the whole app, load the REAL model and score the
# model's own saved input example, and check the web UI and its test-set sample are
# in the image. A broken image fails here, not in production.
RUN python -c "import json, pandas as pd, app.main; \
from pathlib import Path; from app.model_loader import load_model; \
m = load_model(Path('/app/model_artifacts')); \
ex = json.load(open('/app/model_artifacts/input_example.json')); \
p = m.model.predict_proba(pd.DataFrame(ex['data'], columns=ex['columns']))[:, 1]; \
ui = json.load(open('/app/app/static/sample_transactions.json')); \
assert Path('/app/app/static/index.html').is_file() and len(ui['transactions']) > 0; \
print(f'smoke test OK: model v{m.version}, {len(p)} example rows scored; UI sample {len(ui[\"transactions\"])} rows')"

USER 10001
EXPOSE 8000

# Docker-level health check (Kubernetes ignores it and uses its own probes).
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

# One worker per container: Prometheus counters live in process memory, and
# Kubernetes scales by adding replicas. Exec form so uvicorn is PID 1 and gets SIGTERM.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

# Labels last so changing them does not invalidate the cached layers above.
ARG MODEL_VERSION=unknown
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.title="fraud-api" \
      org.opencontainers.image.description="Real-time fraud detection API (FastAPI + RandomForest)" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      fraud.model.name="fraud-detector" \
      fraud.model.version="${MODEL_VERSION}"
