"""Concurrent load test: C parallel clients send real test.csv rows to /predict
for D seconds, then report throughput and latency percentiles.

Usage:  python scripts/load_test.py --url http://127.0.0.1:8001 -c 4 -d 60
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fraud_detection import config  # noqa: E402

FIELDS = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"]


def worker(url: str, rows: list[dict], deadline: float, lat: list, errors: list, offset: int) -> None:
    session = requests.Session()
    i = offset
    while time.perf_counter() < deadline:
        t = time.perf_counter()
        try:
            r = session.post(f"{url}/predict", json=rows[i % len(rows)], timeout=10)
            r.raise_for_status()
            lat.append((time.perf_counter() - t) * 1000)
        except requests.RequestException as e:
            errors.append(repr(e))
        i += 1


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("-c", "--concurrency", type=int, default=4)
    ap.add_argument("-d", "--duration", type=float, default=60)
    args = ap.parse_args()

    rows = pd.read_csv(config.TEST_PATH).sample(5000, random_state=3)[FIELDS].to_dict("records")
    lat: list[float] = []
    errors: list[str] = []
    deadline = time.perf_counter() + args.duration
    threads = [
        threading.Thread(target=worker, args=(args.url, rows, deadline, lat, errors, k * 1000))
        for k in range(args.concurrency)
    ]
    start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start

    a = np.array(lat)
    print(f"concurrency={args.concurrency} duration={elapsed:.1f}s requests={len(a):,} errors={len(errors)} "
          f"throughput={len(a) / elapsed:.1f} req/s")
    print(f"latency ms: p50={np.percentile(a, 50):.1f} p95={np.percentile(a, 95):.1f} "
          f"p99={np.percentile(a, 99):.1f} max={a.max():.1f}")
    if errors:
        print("first error:", errors[0])


if __name__ == "__main__":
    main()
