"""Replay N random REAL transactions from data/test.csv against the running API
(one /predict request each) and compare predicted vs actual labels.

Usage:  python scripts/replay_transactions.py --url http://127.0.0.1:8001 -n 20
        python scripts/replay_transactions.py -n 50 --fraud-share 0.5 --seed 7
--fraud-share oversamples fraud rows so a small replay contains some fraud
(the real ratio is only ~0.3%); leave it unset to sample at the real ratio.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fraud_detection import config  # noqa: E402

FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]
LABEL = {1: "Fraudulent", 0: "Legitimate"}


def sample_rows(df: pd.DataFrame, n: int, fraud_share: float | None, seed: int) -> pd.DataFrame:
    if fraud_share is None:
        return df.sample(n, random_state=seed)
    n_fraud = round(n * fraud_share)
    return pd.concat([
        df[df.isFraud == 1].sample(n_fraud, random_state=seed),
        df[df.isFraud == 0].sample(n - n_fraud, random_state=seed),
    ]).sample(frac=1, random_state=seed)  # shuffle


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("-n", type=int, default=20)
    ap.add_argument("--fraud-share", type=float, default=None)
    ap.add_argument("--seed", type=int, default=None, help="default: different rows every run")
    args = ap.parse_args()

    seed = args.seed if args.seed is not None else int(time.time())
    rows = sample_rows(pd.read_csv(config.TEST_PATH), args.n, args.fraud_share, seed)
    session = requests.Session()
    print(f"Replaying {len(rows)} real test transactions to {args.url}/predict (seed={seed})\n")
    print(f"{'#':>3} {'type':8} {'amount':>14} {'actual':11} {'predicted':11} {'p(fraud)':>9} {'ms':>7}")

    correct, tp, fp, fn = 0, 0, 0, 0
    for i, row in enumerate(rows.itertuples(index=False), 1):
        payload = {f: getattr(row, f) for f in FIELDS}
        r = session.post(f"{args.url}/predict", json=payload, timeout=10)
        r.raise_for_status()
        body = r.json()
        actual, pred = LABEL[int(row.isFraud)], body["prediction"]
        ok = actual == pred
        correct += ok
        tp += actual == pred == "Fraudulent"
        fp += pred == "Fraudulent" and actual == "Legitimate"
        fn += pred == "Legitimate" and actual == "Fraudulent"
        print(f"{i:>3} {row.type:8} {row.amount:>14,.2f} {actual:11} {pred:11} "
              f"{body['fraud_probability']:>9.4f} {body['latency_ms']:>7.2f} {'' if ok else '  <-- WRONG'}")

    n = len(rows)
    print(f"\nAccuracy: {correct}/{n} = {correct / n:.2%}  (model v{body['model_version']})")
    print(f"Actual fraud: {int(rows.isFraud.sum())}  caught: {tp}  missed: {fn}  false alarms: {fp}")
    if args.fraud_share is None:
        print("Note: at the real ~0.3% fraud rate, accuracy is dominated by legit rows; "
              "use --fraud-share 0.5 to see fraud detection.")


if __name__ == "__main__":
    main()
