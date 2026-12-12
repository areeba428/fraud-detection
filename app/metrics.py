"""Prometheus metrics (scraped from GET /metrics in Phase 7).

Note: prometheus_client keeps metrics in process memory, so run ONE uvicorn
worker per container and scale with Kubernetes replicas instead.
"""
from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter(
    "fraud_api_requests_total",
    "HTTP requests handled",
    ["method", "endpoint", "status"],
)
LATENCY = Histogram(
    "fraud_api_request_duration_seconds",
    "HTTP request latency",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
PREDICTIONS = Counter(
    "fraud_predictions_total",
    "Predictions made, by predicted label",
    ["label"],
)
MODEL_INFO = Gauge(
    "fraud_model_info",
    "Loaded model (value is always 1; version in label)",
    ["model_name", "model_version"],
)

MODEL_TEST_FRAUD_RATIO = Gauge(
    "fraud_model_test_fraud_prediction_ratio",
    "Share of the offline test set the loaded model predicted as fraud, (tp+fp)/n from "
    "model_info.json; the baseline the live fraud-prediction ratio is compared with",
    ["model_version"],
)

# Pre-create label values so they appear as 0 before the first prediction.
for _label in ("Fraudulent", "Legitimate"):
    PREDICTIONS.labels(label=_label)
