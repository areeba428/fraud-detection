"""Web UI (Phase 8): the page is served, it loads nothing from other origins, and its
transaction sample is made of REAL rows of the held-out test set with their real labels."""
import importlib.util
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import STATIC_DIR, app
from app.schemas import Transaction
from fraud_detection import config
from fraud_detection.features import build_features

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = STATIC_DIR / "sample_transactions.json"


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def sample():
    assert SAMPLE.is_file(), f"{SAMPLE} missing: run `python scripts/make_ui_sample.py`"
    return json.loads(SAMPLE.read_text())


@pytest.fixture(scope="module")
def test_csv():
    assert config.TEST_PATH.is_file(), "data/test.csv missing: run `python -m fraud_detection.data`"
    return pd.read_csv(config.TEST_PATH)


# ---------- the page ----------
def test_root_serves_the_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    html = r.text
    assert "<title>Fraud Detection</title>" in html
    assert 'src="/static/app.js"' in html and 'href="/static/style.css"' in html
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp


@pytest.mark.parametrize("path", ["/static/app.js", "/static/style.css", "/static/sample_transactions.json"])
def test_static_assets_are_served(client, path):
    r = client.get(path)
    assert r.status_code == 200 and len(r.content) > 0


# src="//cdn..." / href="https://..." / url(https://...) / fetch("https://...")
EXTERNAL_REF = re.compile(
    r"""(?:src|href)\s*=\s*["'](?:https?:)?//"""
    r"""|url\(\s*["']?(?:https?:)?//"""
    r"""|fetch\(\s*["'`]https?://"""
)


def test_ui_uses_no_external_resources():
    """No CDNs: every src/href/url()/fetch in the page, CSS and JS is same-origin."""
    for name in ("index.html", "style.css", "app.js"):
        text = (STATIC_DIR / name).read_text()
        external = re.findall(EXTERNAL_REF, text)
        assert not external, f"{name} references another origin: {external}"


def test_ui_calls_the_real_endpoints():
    js = (STATIC_DIR / "app.js").read_text()
    assert 'fetch("/predict"' in js and 'fetch("/model")' in js and "/static/sample_transactions.json" in js


# ---------- the sample is real test-set data ----------
def test_sample_fields_match_the_api_schema(sample):
    assert sample["fields"] == list(Transaction.model_fields)


def test_sample_counts_and_metadata(sample, test_csv):
    rows = sample["transactions"]
    n_fraud_in_test = int(test_csv.isFraud.sum())
    assert sample["counts"] == {"legitimate": 300, "fraud": min(100, n_fraud_in_test)}
    assert sum(r["isFraud"] == 0 for r in rows) == 300
    assert sum(r["isFraud"] == 1 for r in rows) == min(100, n_fraud_in_test)
    assert sample["random_state"] == 42
    assert sample["test_set_rows"] == len(test_csv) and sample["test_set_frauds"] == n_fraud_in_test
    assert len({r["test_row"] for r in rows}) == len(rows), "duplicate rows in the sample"


def test_every_sample_row_is_a_real_test_row(sample, test_csv):
    """Each row equals data/test.csv at its test_row position: features AND actual label."""
    fields = sample["fields"]
    rows = sample["transactions"]
    src = test_csv.iloc[[r["test_row"] for r in rows]].reset_index(drop=True)
    got = pd.DataFrame(rows)
    assert (got["isFraud"].to_numpy() == src["isFraud"].to_numpy()).all()
    assert (got["type"].to_numpy() == src["type"].to_numpy()).all()
    assert (got["step"].to_numpy() == src["step"].to_numpy()).all()
    for f in fields[2:]:
        np.testing.assert_array_equal(got[f].to_numpy(), src[f].to_numpy(), err_msg=f)


def test_sample_is_reproducible(sample, test_csv):
    """Re-running scripts/make_ui_sample.py's logic gives exactly the committed recipe's output."""
    make = _load_script("make_ui_sample")
    assert make.build_sample(test_csv, 300, 100, 42) == sample


def test_api_accepts_every_sample_row(client, sample):
    """The UI sends exactly these fields; the API must score all of them like the model does."""
    fields = sample["fields"]
    rows = sample["transactions"]
    r = client.post("/predict/batch", json={"transactions": [{f: t[f] for f in fields} for t in rows]})
    assert r.status_code == 200
    got = np.array([p["fraud_probability"] for p in r.json()["predictions"]])
    direct = app.state.model.model.predict_proba(build_features(pd.DataFrame(rows)[fields]))[:, 1]
    np.testing.assert_allclose(got, direct, rtol=0, atol=1e-12)
