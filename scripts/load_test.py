"""Concurrent load test: C parallel clients send real test.csv rows to /predict
for D seconds, then report throughput and latency percentiles.

Usage:  python scripts/load_test.py --url http://127.0.0.1:8001 -c 4 -d 60
        python scripts/load_test.py --url http://<minikube-ip>:30080 -c 6 -d 120 --no-keepalive

--no-keepalive opens a new connection per request. Kubernetes Services balance
per CONNECTION, so with keep-alive each client sticks to one pod; use this flag
to spread load over all pods (HPA and rolling-update tests).
--fail-on-error exits with code 1 if any request failed (for CI).
--stop-file PATH stops the test early as soon as PATH exists (CI: keep load running
exactly as long as a deployment takes).
--invalid-every N makes every Nth request of each client deliberately invalid (a real row
with one defect: negative amount, unsupported type, misspelled field, missing field).
The API must reject those with 422; one that is accepted counts as an error.
"""
from __future__ import annotations

import argparse
import os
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


def corrupt(row: dict, k: int) -> dict:
    """A real row with one defect the API must reject (422)."""
    bad = dict(row)
    kind = k % 4
    if kind == 0:
        bad["amount"] = -abs(bad["amount"]) - 1.0      # money must be >= 0
    elif kind == 1:
        bad["type"] = "PAYMENT"                         # model only scores TRANSFER/CASH_OUT
    elif kind == 2:
        bad["oldbalanceOrig"] = bad.pop("oldbalanceOrg")  # misspelled field (extra="forbid")
    else:
        bad.pop("newbalanceDest")                       # missing field
    return bad


def worker(url: str, rows: list[dict], deadline: float, lat: list, errors: list, offset: int,
           keepalive: bool, stop_file: str | None = None, invalid_every: int = 0,
           rejected: list | None = None) -> None:
    session = requests.Session()
    if not keepalive:
        session.headers["Connection"] = "close"
    i = offset
    n = 0
    while time.perf_counter() < deadline and not (stop_file and os.path.exists(stop_file)):
        n += 1
        row = rows[i % len(rows)]
        t = time.perf_counter()
        try:
            if invalid_every and n % invalid_every == 0:
                r = session.post(f"{url}/predict", json=corrupt(row, n // invalid_every), timeout=10)
                if r.status_code == 422:
                    rejected.append(1)
                else:
                    errors.append(f"invalid request answered {r.status_code}, expected 422")
            else:
                r = session.post(f"{url}/predict", json=row, timeout=10)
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
    ap.add_argument("--no-keepalive", action="store_true")
    ap.add_argument("--fail-on-error", action="store_true")
    ap.add_argument("--stop-file", default=None)
    ap.add_argument("--invalid-every", type=int, default=0, help="every Nth request is invalid (expect 422)")
    args = ap.parse_args()

    rows = pd.read_csv(config.TEST_PATH).sample(5000, random_state=3)[FIELDS].to_dict("records")
    lat: list[float] = []
    errors: list[str] = []
    rejected: list[int] = []
    deadline = time.perf_counter() + args.duration
    threads = [
        threading.Thread(
            target=worker,
            args=(args.url, rows, deadline, lat, errors, k * 1000, not args.no_keepalive, args.stop_file,
                  args.invalid_every, rejected),
        )
        for k in range(args.concurrency)
    ]
    start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start

    a = np.array(lat) if lat else np.array([0.0])
    print(f"concurrency={args.concurrency} keepalive={not args.no_keepalive} duration={elapsed:.1f}s "
          f"requests={len(lat):,} errors={len(errors)} throughput={len(lat) / elapsed:.1f} req/s")
    print(f"latency ms: p50={np.percentile(a, 50):.1f} p95={np.percentile(a, 95):.1f} "
          f"p99={np.percentile(a, 99):.1f} max={a.max():.1f}")
    if args.invalid_every:
        print(f"invalid requests rejected with 422: {len(rejected):,}")
    if errors:
        print("first error:", errors[0])
        if args.fail_on_error:
            sys.exit(1)


if __name__ == "__main__":
    main()
