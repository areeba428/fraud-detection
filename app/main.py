"""Fraud detection inference API.

Run:   uvicorn app.main:app --host 127.0.0.1 --port 8001
Docs:  http://127.0.0.1:8001/docs
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.metrics import LATENCY, MODEL_INFO, MODEL_TEST_FRAUD_RATIO, PREDICTIONS, REQUESTS
from app.model_loader import LoadedModel, load_model
from app.schemas import (
    BatchItem,
    BatchRequest,
    BatchResponse,
    PredictionResponse,
    Transaction,
)
from app.settings import get_settings
from fraud_detection.features import build_features

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("fraud-api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.model = None
    # If loading fails, the exception stops startup: the process exits with a
    # clear error (a pod would go to CrashLoopBackOff instead of serving junk).
    loaded = load_model(settings.model_path, settings.model_n_jobs)
    app.state.model = loaded
    MODEL_INFO.labels(model_name=loaded.info.get("name", "fraud-detector"), model_version=loaded.version).set(1)
    ratio = offline_fraud_prediction_ratio(loaded.info)
    if ratio is not None:
        MODEL_TEST_FRAUD_RATIO.labels(model_version=loaded.version).set(ratio)
    log.info(
        "Loaded model %s v%s (training run %s) from %s; decision_threshold=%s, max_batch_size=%s",
        loaded.info.get("name"),
        loaded.version,
        loaded.info.get("run_name", "unknown"),
        settings.model_path,
        settings.decision_threshold,
        settings.max_batch_size,
    )
    yield


app = FastAPI(
    title="Fraud Detection API",
    description="Scores PaySim TRANSFER / CASH_OUT transactions with the RandomForest "
    "registered in MLflow as fraud-detector@champion.",
    version="1.0.0",
    lifespan=lifespan,
)


# ---------- web UI (Phase 8): one static page that calls this API ----------
STATIC_DIR = Path(__file__).resolve().parent / "static"
# Strict policy for the UI only: everything from this origin, no inline code, no CDNs.
# (Not applied to /docs, whose Swagger UI loads its assets from a CDN.)
UI_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


@app.middleware("http")
async def ui_security_headers(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith("/static/"):
        response.headers.update(UI_SECURITY_HEADERS)
    return response


@app.middleware("http")
async def prometheus_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    # Use the route template (e.g. "/predict"), not the raw URL, to keep label
    # cardinality bounded; unknown paths are grouped together.
    route = request.scope.get("route")
    endpoint = getattr(route, "path", None)
    if endpoint is None:
        # Files under the /static mount carry no route; group them as one endpoint.
        endpoint = "/static" if request.url.path.startswith("/static/") else "unmatched"
    if endpoint != "/metrics":
        LATENCY.labels(request.method, endpoint).observe(time.perf_counter() - start)
    REQUESTS.labels(request.method, endpoint, str(response.status_code)).inc()
    # Lets clients (and a rolling update observer) see which model answered.
    loaded = request.app.state.model
    if loaded is not None:
        response.headers["X-Model-Version"] = str(loaded.version)
    return response


def offline_fraud_prediction_ratio(info: dict) -> float | None:
    """(tp + fp) / n on the offline test set, from the exported model_info.json."""
    m = info.get("test_metrics", {})
    try:
        n = m["test_tn"] + m["test_fp"] + m["test_fn"] + m["test_tp"]
        return (m["test_tp"] + m["test_fp"]) / n if n else None
    except KeyError:
        return None


def _loaded(request: Request) -> LoadedModel:
    loaded = request.app.state.model
    if loaded is None:
        raise HTTPException(status_code=503, detail="Model not loaded")
    return loaded


# One inference at a time per process. A RandomForest prediction hands the GIL
# back and forth once per tree (200x); with several request threads competing,
# those hand-offs stall each other and throughput DROPS (measured: 17.9 req/s
# with 1 client vs 7.5 req/s with 4). Serialising keeps one core fully busy;
# more throughput comes from more Kubernetes replicas.
_INFERENCE_LOCK = threading.Lock()


def _score(loaded: LoadedModel, transactions: list[Transaction]) -> np.ndarray:
    X = build_features(pd.DataFrame([t.model_dump() for t in transactions]))
    with _INFERENCE_LOCK:
        return loaded.model.predict_proba(X)[:, 1]


def _label(p: float) -> str:
    return "Fraudulent" if p >= settings.decision_threshold else "Legitimate"


@app.get("/health")
def health() -> dict:
    """Liveness: the process is up and serving HTTP."""
    return {"status": "ok"}


@app.get("/ready")
def ready(request: Request, response: Response) -> dict:
    """Readiness: the model is loaded and can serve predictions."""
    loaded = request.app.state.model
    if loaded is None:
        response.status_code = 503
        return {"status": "not ready"}
    return {"status": "ready", "model_version": loaded.version}


@app.get("/model")
def model_info(request: Request) -> dict:
    loaded = _loaded(request)
    return {**loaded.info, "decision_threshold": settings.decision_threshold}


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# Prediction endpoints are plain `def`: FastAPI runs them in a worker thread, so
# CPU-bound inference does not block the event loop.
@app.post("/predict", response_model=PredictionResponse)
def predict(transaction: Transaction, request: Request) -> PredictionResponse:
    loaded = _loaded(request)
    start = time.perf_counter()
    p = float(_score(loaded, [transaction])[0])
    label = _label(p)
    PREDICTIONS.labels(label=label).inc()
    return PredictionResponse(
        prediction=label,
        fraud_probability=p,
        model_version=loaded.version,
        latency_ms=round((time.perf_counter() - start) * 1000, 3),
    )


@app.post("/predict/batch", response_model=BatchResponse)
def predict_batch(batch: BatchRequest, request: Request) -> BatchResponse:
    if len(batch.transactions) > settings.max_batch_size:
        raise HTTPException(
            status_code=422,
            detail=f"Batch has {len(batch.transactions)} transactions; maximum is {settings.max_batch_size}",
        )
    loaded = _loaded(request)
    start = time.perf_counter()
    probs = _score(loaded, batch.transactions)
    items = [BatchItem(prediction=_label(float(p)), fraud_probability=float(p)) for p in probs]
    fraud_count = sum(i.prediction == "Fraudulent" for i in items)
    PREDICTIONS.labels(label="Fraudulent").inc(fraud_count)
    PREDICTIONS.labels(label="Legitimate").inc(len(items) - fraud_count)
    return BatchResponse(
        predictions=items,
        count=len(items),
        fraud_count=fraud_count,
        model_version=loaded.version,
        latency_ms=round((time.perf_counter() - start) * 1000, 3),
    )
