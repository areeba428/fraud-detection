"""API tests against the REAL exported model (scripts/export_model.py) and REAL
rows from the held-out test set. No mocks, no hardcoded predictions: expected
values are computed by calling the same model directly."""
import re

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app, settings
from app.model_loader import load_model
from fraud_detection import config
from fraud_detection.features import build_features

FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]


@pytest.fixture(scope="module")
def client():
    assert (settings.model_path / "MLmodel").is_file(), (
        f"No exported model at {settings.model_path}: run `python scripts/export_model.py` first"
    )
    with TestClient(app) as c:  # "with" runs startup, i.e. loads the real model
        yield c


@pytest.fixture(scope="module")
def test_rows():
    assert config.TEST_PATH.is_file(), "data/test.csv missing: run `python -m fraud_detection.data`"
    df = pd.read_csv(config.TEST_PATH)
    return {
        "fraud": df[df.isFraud == 1].sample(100, random_state=0).reset_index(drop=True),
        "legit": df[df.isFraud == 0].sample(100, random_state=0).reset_index(drop=True),
    }


def direct_proba(rows: pd.DataFrame) -> np.ndarray:
    """What the model itself says, bypassing HTTP, for comparison."""
    return app.state.model.model.predict_proba(build_features(rows[FIELDS]))[:, 1]


def metric_value(text: str, name: str, labels: str) -> float:
    m = re.search(rf"^{re.escape(name)}\{{{re.escape(labels)}\}} ([0-9.e+]+)$", text, re.M)
    return float(m.group(1)) if m else 0.0


# ---------- probes ----------
def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_ready_reports_loaded_model(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "model_version": app.state.model.version}


# ---------- predictions on real rows ----------
@pytest.mark.parametrize("kind", ["fraud", "legit"])
def test_predict_single_real_row(client, test_rows, kind):
    row = test_rows[kind].iloc[[0]]
    r = client.post("/predict", json=row[FIELDS].iloc[0].to_dict())
    assert r.status_code == 200
    body = r.json()
    expected = direct_proba(row)[0]
    assert body["fraud_probability"] == pytest.approx(expected, abs=1e-12)
    assert body["prediction"] == ("Fraudulent" if expected >= settings.decision_threshold else "Legitimate")
    assert body["model_version"] == app.state.model.version
    assert body["latency_ms"] > 0
    assert r.headers["X-Model-Version"] == str(app.state.model.version)


def test_predict_detects_real_fraud_and_passes_real_legit(client, test_rows):
    """Single-request path on 100 real fraud + 100 real legit rows."""
    preds = {
        kind: [client.post("/predict", json=r).json()["prediction"] for r in rows[FIELDS].to_dict("records")]
        for kind, rows in test_rows.items()
    }
    recall = np.mean([p == "Fraudulent" for p in preds["fraud"]])
    false_positive_rate = np.mean([p == "Fraudulent" for p in preds["legit"]])
    assert recall >= 0.95, recall
    assert false_positive_rate <= 0.05, false_positive_rate


def test_batch_matches_direct_model(client, test_rows):
    rows = pd.concat([test_rows["fraud"], test_rows["legit"]], ignore_index=True)
    r = client.post("/predict/batch", json={"transactions": rows[FIELDS].to_dict("records")})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == len(rows)
    probs = np.array([p["fraud_probability"] for p in body["predictions"]])
    np.testing.assert_allclose(probs, direct_proba(rows), atol=1e-12)
    assert body["fraud_count"] == int((probs >= settings.decision_threshold).sum())


# ---------- validation ----------
@pytest.mark.parametrize(
    "change",
    [
        {"type": "PAYMENT"},       # type the model was not trained on
        {"amount": -5.0},          # negative amount
        {"oldbalanceDest": -1.0},  # negative balance
        {"step": 0},               # steps start at 1
        {"oldbalanceOrig": 1.0},   # misspelled / unknown field
        {"amount": "abc"},         # wrong type
    ],
)
def test_invalid_single_input_is_422(client, test_rows, change):
    row = {**test_rows["fraud"].iloc[0][FIELDS].to_dict(), **change}
    assert client.post("/predict", json=row).status_code == 422


def test_missing_field_is_422(client, test_rows):
    row = test_rows["fraud"].iloc[0][FIELDS].to_dict()
    del row["amount"]
    assert client.post("/predict", json=row).status_code == 422


def test_empty_batch_is_422(client):
    assert client.post("/predict/batch", json={"transactions": []}).status_code == 422


def test_oversized_batch_is_422(client, test_rows):
    row = test_rows["legit"].iloc[0][FIELDS].to_dict()
    r = client.post("/predict/batch", json={"transactions": [row] * (settings.max_batch_size + 1)})
    assert r.status_code == 422 and "maximum" in r.json()["detail"]


# ---------- metrics ----------
def test_metrics_endpoint_counts_requests_and_labels(client, test_rows):
    before = client.get("/metrics").text
    rows = pd.concat([test_rows["fraud"].head(5), test_rows["legit"].head(5)], ignore_index=True)
    labels = [client.post("/predict", json=r).json()["prediction"] for r in rows[FIELDS].to_dict("records")]

    r = client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    after = r.text
    for label in ("Fraudulent", "Legitimate"):
        delta = metric_value(after, "fraud_predictions_total", f'label="{label}"') - metric_value(
            before, "fraud_predictions_total", f'label="{label}"'
        )
        assert delta == labels.count(label)
    req = 'endpoint="/predict",method="POST",status="200"'
    assert metric_value(after, "fraud_api_requests_total", req) - metric_value(
        before, "fraud_api_requests_total", req
    ) == 10
    assert 'fraud_api_request_duration_seconds_bucket{endpoint="/predict",le="0.1",method="POST"}' in after
    assert f'model_version="{app.state.model.version}"' in after


def test_slim_loader_is_identical_to_mlflow_loader(test_rows):
    """The API loads model.skops without MLflow. Prove it is the same model:
    identical predictions to mlflow.sklearn.load_model on the same folder."""
    mlflow_sklearn = pytest.importorskip("mlflow.sklearn")  # dev venv only; not in the image
    reference = mlflow_sklearn.load_model(str(settings.model_path))
    reference.n_jobs = 1  # parallel summation order adds ~1e-16 noise; compare exactly
    slim = load_model(settings.model_path, n_jobs=1).model
    rows = pd.concat([test_rows["fraud"], test_rows["legit"]], ignore_index=True)
    X = build_features(rows[FIELDS])
    np.testing.assert_array_equal(reference.predict_proba(X), slim.predict_proba(X))


def test_metrics_expose_test_set_fraud_ratio(client):
    """The fraud-ratio alert baseline comes from the model's own offline test results."""
    m = app.state.model.info["test_metrics"]
    expected = (m["test_tp"] + m["test_fp"]) / (m["test_tn"] + m["test_fp"] + m["test_fn"] + m["test_tp"])
    line = next(
        ln for ln in client.get("/metrics").text.splitlines()
        if ln.startswith("fraud_model_test_fraud_prediction_ratio{")
    )
    assert f'model_version="{app.state.model.version}"' in line
    assert float(line.split()[-1]) == pytest.approx(expected)
    assert 0 < expected < 0.05  # PaySim TRANSFER/CASH_OUT: a fraction of a percent
