"""Send the held-out test set through a running API and compute real metrics.

Verifies that a deployed service (local uvicorn, Docker, Kubernetes) reproduces
the offline test results, and reports single-request latency.

Usage:  python scripts/evaluate_api.py --url http://127.0.0.1:8001 [--limit N]
        python scripts/evaluate_api.py --url ... --check-against model_artifacts/model_info.json
        python scripts/evaluate_api.py --url ... --reference CLAUDE.md
        python scripts/evaluate_api.py --url ... --limit 20000 --min-pr-auc 0.95
--check-against exits with code 1 unless TN/FP/FN/TP equal the offline test
results recorded for the deployed model (full test set only).
--reference exits with code 1 unless the metrics equal the reference block in
CLAUDE.md (counts exactly, precision/recall to 4 decimals; full test set only).
--min-pr-auc exits with code 1 if PR-AUC is below the bound (for sampled smoke tests).
"""
from __future__ import annotations

import argparse
import json
import re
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


def read_reference(path: Path) -> dict[str, float]:
    """key=value lines of the first code block after the 'reference-metrics' marker."""
    text = path.read_text()
    marker = text.find("reference-metrics")
    if marker < 0:
        raise SystemExit(f"No 'reference-metrics' marker in {path}")
    block = re.search(r"```[a-z]*\n(.*?)```", text[marker:], re.S)
    if not block:
        raise SystemExit(f"No code block after the reference-metrics marker in {path}")
    ref = {}
    for line in block.group(1).splitlines():
        if "=" in line:
            key, value = (part.strip() for part in line.split("=", 1))
            ref[key] = float(value)
    if not ref:
        raise SystemExit(f"Reference block in {path} has no key=value lines")
    return ref


def compare_to_reference(metrics: dict, ref: dict[str, float]) -> dict:
    """Counts must match exactly; rates must match when rounded to the reference's 4 decimals."""
    diffs = {}
    for key, expected in ref.items():
        got = metrics.get(key)
        if got is None:
            diffs[key] = (expected, "missing")
        elif key in ("test_tn", "test_fp", "test_fn", "test_tp"):
            if int(got) != int(expected):
                diffs[key] = (int(expected), int(got))
        elif round(float(got), 4) != round(expected, 4):
            diffs[key] = (expected, round(float(got), 4))
    return diffs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("--batch-size", type=int, default=1000)
    ap.add_argument("--limit", type=int, default=None, help="stratified sample size (default: full test set)")
    ap.add_argument("--latency-requests", type=int, default=200)
    ap.add_argument("--check-against", type=Path, default=None)
    ap.add_argument("--reference", type=Path, default=None, help="CLAUDE.md with a reference-metrics block")
    ap.add_argument("--min-pr-auc", type=float, default=None)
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

    if args.reference:
        ref = read_reference(args.reference)
        diffs = compare_to_reference(metrics, ref)
        if diffs or args.limit:
            print(f"CHECK FAILED vs reference metrics in {args.reference} (expected, got): "
                  f"{diffs or 'use the full test set'}")
            sys.exit(1)
        print(f"CHECK PASSED: {len(ref)} metrics identical to the reference in {args.reference}")

    if args.min_pr_auc is not None:
        if metrics["test_pr_auc"] < args.min_pr_auc:
            print(f"CHECK FAILED: PR-AUC {metrics['test_pr_auc']:.4f} < {args.min_pr_auc}")
            sys.exit(1)
        print(f"CHECK PASSED: PR-AUC {metrics['test_pr_auc']:.4f} >= {args.min_pr_auc}")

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
