# Phase 8 evidence: minimal web UI

All output below was produced on 2026-12-12 (times UTC; `[deploy hh:mm:ss]` lines are local
time, UTC+5). The UI is `app/static/` (index.html, style.css, app.js), served by the API at `/`,
and deployed only through Jenkins (`scripts/deploy.sh` -> Terraform).

## 1. The sample of the real held-out test set

```
$ python scripts/make_ui_sample.py
Wrote app/static/sample_transactions.json: 300 legitimate + 100 fraud rows from test.csv (554,082 rows), random_state=42
$ md5sum app/static/sample_transactions.json      # run twice: identical
285678fb85ba3c07f4f590c3de3860dc  app/static/sample_transactions.json
285678fb85ba3c07f4f590c3de3860dc  app/static/sample_transactions.json
```

First two entries (each row keeps its actual label and its 0-based position in `test.csv`):

```
{'test_row': 468007, 'isFraud': 0, 'step': 396, 'type': 'CASH_OUT', 'amount': 111950.2, 'oldbalanceOrg': 0.0, 'newbalanceOrig': 0.0, 'oldbalanceDest': 908393.06, 'newbalanceDest': 1020343.25}
{'test_row': 501080, 'isFraud': 0, 'step': 166, 'type': 'CASH_OUT', 'amount': 176589.03, 'oldbalanceOrg': 5134.0, 'newbalanceOrig': 0.0, 'oldbalanceDest': 0.0, 'newbalanceDest': 176589.03}
```

The file is generated, not committed (`.gitignore`: data stays out of Git, like
`model_artifacts/`). Jenkins generates it in the Export stage; `scripts/build_image.sh` refuses
to build without it; the image's build-time smoke test checks it is inside the image.

## 2. Tests (35 passed, 11 new in `tests/test_ui.py`)

| Test | Checks |
|---|---|
| `test_root_serves_the_page` | `/` returns the HTML page with its CSS/JS and the CSP header |
| `test_static_assets_are_served` (x3) | app.js, style.css, sample_transactions.json |
| `test_ui_uses_no_external_resources` | no `src`/`href`/`url()`/`fetch` to another origin in HTML, CSS or JS (the pattern was checked against CDN examples: matches them, ignores `/docs` and `/predict`) |
| `test_ui_calls_the_real_endpoints` | the JS calls `/predict`, `/model` and the sample |
| `test_sample_fields_match_the_api_schema` | sample fields == `Transaction` fields |
| `test_sample_counts_and_metadata` | 300 legitimate, 100 fraud, seed 42, test-set totals, no duplicates |
| `test_every_sample_row_is_a_real_test_row` | **every** row equals `data/test.csv` at `test_row`: all 7 features and `isFraud` |
| `test_sample_is_reproducible` | regenerating with seed 42 gives exactly the file |
| `test_api_accepts_every_sample_row` | `/predict/batch` with all 400 rows == the model's own `predict_proba` (atol 1e-12) |

Jenkins build #8: `35 passed, 1 warning in 16.09s`.

## 3. Jenkins build #8: commit `3316ed3`, triggered by the push

Stage view (Pipeline Graph View, `/job/fraud-detection/8/stages/tree`):

| Stage | Result | Duration |
|---|---|---|
| Checkout | success | 3 s |
| Install deps | success | 1 s |
| Static checks | success | 10 s |
| Export model (+ UI sample) | success | 7 s |
| Unit tests | success | 16 s |
| Build image | success | 13 s |
| Container smoke test | success | 15 s |
| Deploy | success | 107 s |
| Verify | success | 128 s |
| Post Actions | success | 1 s |

Total 5.1 min, "Started by an SCM change".

```
[2026-12-12T08:02:39.539Z] Commit message: "Phase 8: minimal web UI served at "/""
[2026-12-12T08:02:57.751Z] Wrote app/static/sample_transactions.json: 300 legitimate + 100 fraud rows from test.csv (554,082 rows), random_state=42
[2026-12-12T08:03:12.973Z] ======================== 35 passed, 1 warning in 16.09s ========================
[2026-12-12T08:03:24.484Z] #18 6.087 smoke test OK: model v1, 5 example rows scored; UI sample 400 rows
Serving before deploy: fraud-api:v1-3fd5a09
~ image                      = "fraud-api:v1-3fd5a09" -> "fraud-api:v1-3316ed3"
[2026-12-12T08:04:29.471Z] Plan: 0 to add, 1 to change, 0 to destroy.
[2026-12-12T08:05:20.568Z] Apply complete! Resources: 0 added, 1 changed, 0 destroyed.
[2026-12-12T08:05:28.256Z] concurrency=1 keepalive=False duration=112.0s requests=2,330 errors=0 throughput=20.8 req/s
deployment.apps/fraud-api   3/3     3            3           42m   fraud-api    fraud-api:v1-3316ed3
replicaset.apps/fraud-api-5c977dcc5   3         3         3       59s   fraud-api    fraud-api:v1-3316ed3
replicaset.apps/fraud-api-54c84887c   0         0         0       34m   fraud-api    fraud-api:v1-3fd5a09
[2026-12-12T08:05:31.904Z] GET / -> HTTP 200, text/html; charset=utf-8, 5653 bytes
[2026-12-12T08:05:31.904Z] <title>Fraud Detection</title>
[2026-12-12T08:05:31.904Z] UI sample: {'legitimate': 300, 'fraud': 100} rows from data/test.csv
[2026-12-12T08:06:34.511Z] 6/6 active targets up
[2026-12-12T08:07:36.946Z] CHECK PASSED: 6 metrics identical to the reference in CLAUDE.md
[2026-12-12T08:07:38.078Z] SUCCESS: fraud-api:v1-3316ed3 is deployed to Minikube profile fraud-detection and reproduces the reference metrics.
Finished: SUCCESS
```

**0 failed out of 2,330 requests** sent during the rollout (one client, a new connection per
request, real test rows). The UI check (`GET /`, title, sample) is now part of
`scripts/k8s_verify.sh`'s smoke test, so every Jenkins build checks it.

## 4. Verified through the Minikube Service URL after the build

```
Deployment image: fraud-api:v1-3316ed3  ready 3/3
  pod fraud-api-5c977dcc5-7fq5n 1/1 Running
  pod fraud-api-5c977dcc5-r2nnp 1/1 Running
  pod fraud-api-5c977dcc5-xh9zl 1/1 Running
GET http://192.168.58.2:30080/ -> 200 text/html; charset=utf-8 5653 B
GET http://192.168.58.2:30080/static/app.js -> 200 text/javascript; charset=utf-8 11462 B
GET http://192.168.58.2:30080/static/style.css -> 200 text/css; charset=utf-8 6765 B
GET http://192.168.58.2:30080/static/sample_transactions.json -> 200 application/json 91105 B
content-security-policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'
x-content-type-options: nosniff
```

The page's own requests, replayed with real sample rows (what "Load random real transaction" +
"Predict" do), and one invalid row (what the 422 display shows):

```
GET /model -> fraud-detector @champion v1, threshold 0.5
POST /predict test_row 24325 (TRANSFER, amount 99,139.27): Fraudulent p=1.0000, actual Fraudulent, correct=True, 31.593 ms, model v1
POST /predict test_row 468007 (CASH_OUT, amount 111,950.20): Legitimate p=0.0046, actual Legitimate, correct=True, 37.944 ms, model v1
POST /predict invalid row -> HTTP 422: type: Input should be 'TRANSFER' or 'CASH_OUT'; amount: Input should be greater than or equal to 0
```

Full test set through the Service, still identical to the reference:

```
Scored 554,082 transactions via /predict/batch in 38.0s (14,563 tx/s)
  test_precision   0.9490
  test_recall      0.9976
  test_f1          0.9727
  test_pr_auc      0.9981
  test_roc_auc     0.9987
  test_tn          552,351
  test_fp          88
  test_fn          4
  test_tp          1,639
CHECK PASSED: confusion matrix identical to offline test results in model_artifacts/model_info.json
CHECK PASSED: 6 metrics identical to the reference in CLAUDE.md
/predict latency over 200 sequential requests: p50=28.6 ms  p95=36.1 ms  p99=43.5 ms
```

## 5. What was not tested automatically

The page's JavaScript was not executed here: this machine has no browser or JavaScript runtime,
and a headless browser was not added to the project for this. The tests cover everything the
script depends on (the page, assets, sample, endpoints, the 422 format), and the requests it makes
were replayed above; the click-through itself is checked in a browser when the screenshots are
taken (README, "Phase 8 screenshots").
