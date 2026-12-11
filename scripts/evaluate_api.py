"""Send the held-out test set through a running API and compute real metrics.

Verifies that a deployed service (local uvicorn, Docker, Kubernetes) reproduces
the offline test results, and reports single-request latency.

Usage:  python scripts/evaluate_api.py --url http://127.0.0.1:8001 [--limit N]
        python scripts/evaluate_api.py --url ... --check-against model_artifacts/model_info.json
--check-against exits with code 1 unless TN/FP/FN/TP equal the offline test
results recorded for the deployed model (full test set only).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fraud_detection import config  # noqa: E402
from fraud_detection.evaluate import compute_metrics  # noqa: E402

FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("--batch-size", type=int, default=1000)
    ap.add_argument("--limit", type=int, default=None, help="stratified sample size (default: full test set)")
    ap.add_argument("--latency-requests", type=int, default=200)
    ap.add_argument("--check-against", type=Path, default=None)
    args = ap.parse_args()

    df = pd.read_csv(config.TEST_PATH)
    if args.limit:
        df = df.groupby("isFraud", group_keys=False).sample(frac=args.limit / len(df), random_state=0)
    health = requests.get(f"{args.url}/ready", timeout=10).json()
    print(f"API {args.url}: {health}")

    session = requests.Session()
    t0 = time.perf_counter()
    probs = []
    for start in range(0, len(df), args.batch_size):
        chunk = df.iloc[start:start + args.batch_size][FIELDS].to_dict("records")
        r = session.post(f"{args.url}/predict/batch", json={"transactions": chunk}, timeout=120)
        r.raise_for_status()
        probs.extend(p["fraud_probability"] for p in r.json()["predictions"])
    elapsed = time.perf_counter() - t0
    metrics, _ = compute_metrics(df["isFraud"].to_numpy(), np.array(probs), config.DECISION_THRESHOLD)
    print(f"Scored {len(df):,} transactions via /predict/batch in {elapsed:.1f}s "
          f"({len(df) / elapsed:,.0f} tx/s)")
    for k, v in metrics.items():
        print(f"  {k:16s} {v:.4f}" if isinstance(v, float) else f"  {k:16s} {v:,}")

    if args.check_against:
        expected = json.loads(args.check_against.read_text())["test_metrics"]
        keys = ["test_tn", "test_fp", "test_fn", "test_tp"]
        diffs = {k: (int(expected[k]), metrics[k]) for k in keys if int(expected[k]) != metrics[k]}
        if diffs or args.limit:
            print(f"CHECK FAILED vs {args.check_against} (expected, got): {diffs or 'use the full test set'}")
            sys.exit(1)
        print(f"CHECK PASSED: confusion matrix identical to offline test results in {args.check_against}")

    rows = df[FIELDS].sample(args.latency_requests, random_state=1).to_dict("records")
    lat = []
    for row in rows:
        t = time.perf_counter()
        session.post(f"{args.url}/predict", json=row, timeout=10).raise_for_status()
        lat.append((time.perf_counter() - t) * 1000)
    print(f"/predict latency over {len(lat)} sequential requests: "
          f"p50={np.percentile(lat, 50):.1f} ms  p95={np.percentile(lat, 95):.1f} ms  "
          f"p99={np.percentile(lat, 99):.1f} ms")


if __name__ == "__main__":
    main()
