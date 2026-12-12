"""Build the web UI's transaction sample from the REAL held-out test set.

Takes a reproducible random sample of data/test.csv (by default 300 legitimate rows and
up to 100 fraudulent rows, random_state=42) and writes app/static/sample_transactions.json
with each row's actual label (isFraud) and its position in test.csv (test_row), so every
row can be traced back to the file.

The output is generated, not committed (data never goes into Git): CI runs this script
before building the image, and scripts/build_image.sh refuses to build without it.

Usage:  python scripts/make_ui_sample.py [--legit 300] [--fraud 100] [--seed 42] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fraud_detection import config  # noqa: E402

FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]
DEFAULT_OUT = ROOT / "app" / "static" / "sample_transactions.json"


def build_sample(test: pd.DataFrame, n_legit: int = 300, n_fraud: int = 100, seed: int = 42) -> dict:
    """Sample rows by class, keep their test.csv positions, shuffle the result (same seed)."""
    legit = test[test.isFraud == 0].sample(n_legit, random_state=seed)
    fraud_pool = test[test.isFraud == 1]
    fraud = fraud_pool.sample(min(n_fraud, len(fraud_pool)), random_state=seed)
    rows = pd.concat([legit, fraud]).sample(frac=1, random_state=seed)

    transactions = []
    for idx, r in rows.iterrows():
        t = {"test_row": int(idx), "isFraud": int(r.isFraud), "step": int(r.step), "type": str(r.type)}
        t.update({f: float(r[f]) for f in FIELDS[2:]})
        transactions.append(t)
    return {
        "description": "Random sample of the REAL held-out test set (data/test.csv). isFraud is the "
        "actual label from the dataset; test_row is the row's 0-based position in test.csv. Fraud is "
        "over-represented here on purpose (the test set has 0.3% fraud) so the demo shows both classes.",
        "source": "data/test.csv",
        "generated_by": "scripts/make_ui_sample.py",
        "random_state": seed,
        "test_set_rows": len(test),
        "test_set_frauds": int(test.isFraud.sum()),
        "counts": {"legitimate": len(legit), "fraud": len(fraud)},
        "fields": FIELDS,
        "transactions": transactions,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--legit", type=int, default=300)
    ap.add_argument("--fraud", type=int, default=100)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    if not config.TEST_PATH.is_file():
        sys.exit(f"{config.TEST_PATH} not found: run `python -m fraud_detection.data` first")
    test = pd.read_csv(config.TEST_PATH)
    sample = build_sample(test, args.legit, args.fraud, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(sample, indent=1) + "\n")
    c = sample["counts"]
    print(f"Wrote {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}: "
          f"{c['legitimate']} legitimate + {c['fraud']} fraud rows from {config.TEST_PATH.name} "
          f"({sample['test_set_rows']:,} rows), random_state={args.seed}")


if __name__ == "__main__":
    main()
