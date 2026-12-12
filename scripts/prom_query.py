"""Query the Prometheus HTTP API: scrape-target health and PromQL results.

Usage:
  python scripts/prom_query.py --url http://<node-ip>:30090 targets \
      --require-job fraud-api=3 --require-job kube-state-metrics --wait 120
  python scripts/prom_query.py --url http://<node-ip>:30090 query \
      'sum(rate(fraud_api_requests_total{job="fraud-api"}[1m]))' [--expect-positive]
  python scripts/prom_query.py --url http://<node-ip>:30090 alerts
  python scripts/prom_query.py --url http://<node-ip>:30090 dashboard \
      infra/terraform/modules/monitoring/dashboards/fraud-api.json

`targets` exits non-zero unless every active target is up and each required job has the
expected number of targets (waiting up to --wait seconds, e.g. right after a rollout).
`query` prints the instant-vector result; --expect-positive fails on an empty result or
a value <= 0. `dashboard` runs every panel query of a Grafana dashboard JSON as an instant query
and fails if any returns no data.
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import requests


def get(url: str, path: str, **params) -> dict:
    r = requests.get(f"{url}{path}", params=params, timeout=15)
    r.raise_for_status()
    body = r.json()
    if body.get("status") != "success":
        raise RuntimeError(f"Prometheus error: {body}")
    return body["data"]


def check_targets(url: str, required: dict[str, int | None]) -> tuple[bool, list[str]]:
    active = get(url, "/api/v1/targets", state="active")["activeTargets"]
    lines = [f"{'JOB':<28} {'INSTANCE':<50} {'POD':<32} {'HEALTH':<7} {'LAST SCRAPE (UTC)':<18} DURATION  ERROR"]
    by_job: dict[str, list[dict]] = {}
    for t in sorted(active, key=lambda t: (t["labels"].get("job", ""), t["labels"].get("instance", ""))):
        job = t["labels"].get("job", "?")
        by_job.setdefault(job, []).append(t)
        lines.append(f"{job:<28} {t['labels'].get('instance', ''):<50} {t['labels'].get('pod', '-'):<32} "
                     f"{t['health']:<7} {t.get('lastScrape', '')[11:19]:<18} "
                     f"{t.get('lastScrapeDuration', 0) * 1000:>5.0f} ms  {t.get('lastError') or '-'}")
    ok = bool(active) and all(t["health"] == "up" for t in active)
    for job, n in required.items():
        got = by_job.get(job, [])
        if not got or (n is not None and len(got) != n):
            ok = False
            lines.append(f"!! job {job}: expected {n if n is not None else '>=1'} targets, found {len(got)}")
    up = sum(t["health"] == "up" for t in active)
    lines.append(f"{up}/{len(active)} active targets up")
    return ok, lines


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="Prometheus base URL")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("targets")
    t.add_argument("--require-job", action="append", default=[], help="JOB or JOB=N")
    t.add_argument("--wait", type=float, default=0, help="seconds to wait for all targets to be up")
    q = sub.add_parser("query")
    q.add_argument("expr")
    q.add_argument("--expect-positive", action="store_true")
    q.add_argument("--time", help="evaluate at this RFC 3339 time (default: now)")
    sub.add_parser("alerts")
    d = sub.add_parser("dashboard")
    d.add_argument("file")
    d.add_argument("--allow-empty", action="append", default=[], help="panel title allowed to be empty")
    args = ap.parse_args()
    url = args.url.rstrip("/")

    if args.cmd == "targets":
        required = {}
        for spec in args.require_job:
            job, _, n = spec.partition("=")
            required[job] = int(n) if n else None
        deadline = time.monotonic() + args.wait
        while True:
            ok, lines = check_targets(url, required)
            if ok or time.monotonic() >= deadline:
                break
            time.sleep(5)
        print("\n".join(lines))
        if not ok:
            sys.exit("CHECK FAILED: not all Prometheus targets are up")
        print("CHECK PASSED: all Prometheus targets up")

    elif args.cmd == "query":
        params = {"query": args.expr, **({"time": args.time} if args.time else {})}
        data = get(url, "/api/v1/query", **params)
        print(f"PromQL{' @ ' + args.time if args.time else ''}: {args.expr}")
        result = data["result"]
        if data["resultType"] == "scalar":
            result = [{"metric": {}, "value": result}]
        for r in result:
            labels = ",".join(f'{k}="{v}"' for k, v in sorted(r["metric"].items())) or "{}"
            print(f"  {labels} => {r['value'][1]}")
        if not result:
            print("  (empty result)")
        if args.expect_positive:
            vals = [float(r["value"][1]) for r in result]
            if not vals or not all(v > 0 for v in vals):
                sys.exit("CHECK FAILED: expected a positive result")
            print("CHECK PASSED: result is positive")

    elif args.cmd == "dashboard":
        dash = json.load(open(args.file))
        empty = []
        for panel in dash["panels"]:
            for t in panel.get("targets", []):
                result = get(url, "/api/v1/query", query=t["expr"])["result"]
                vals = [r["value"][1] for r in result]
                shown = ", ".join(v[:10] for v in vals[:4]) + (" ..." if len(vals) > 4 else "")
                print(f"{panel['title'][:44]:<45} {t.get('legendFormat', '')[:30]:<31} "
                      f"{len(result):>3} series  {shown or '(no data)'}")
                if not result and panel["title"] not in args.allow_empty:
                    empty.append(f"{panel['title']} / {t.get('legendFormat')}")
        if empty:
            sys.exit("CHECK FAILED: no data for: " + "; ".join(empty))
        print("CHECK PASSED: every panel query returns data")

    else:  # alerts
        alerts = get(url, "/api/v1/alerts")["alerts"]
        for a in alerts:
            print(f"  {a['labels']['alertname']:<30} {a['state']:<8} since {a.get('activeAt', '?')}  "
                  f"value={a.get('value', '?')}")
        if not alerts:
            print("  (no pending or firing alerts)")


if __name__ == "__main__":
    main()
