# Phase 7 evidence: monitoring with Prometheus and Grafana

All output below was produced on 2026-12-12 on the Minikube profile `fraud-detection`
(node IP 192.168.58.2). Times are UTC unless marked local (`[deploy hh:mm:ss]` lines are UTC+5).
Commands are the committed scripts: `scripts/deploy.sh`, `scripts/monitoring_traffic.sh`,
`scripts/prom_query.py`, `scripts/alert_test.sh`, `scripts/k8s_verify.sh`.

| Item | Value |
|---|---|
| Prometheus | chart prometheus-community/prometheus **31.0.2** (Prometheus 3.16.0), NodePort 30090 |
| Grafana | chart grafana-community/grafana **14.9.0** (Grafana 13.4.0), NodePort 30030 |
| Namespace | `monitoring` (API stays in `fraud-detection`) |
| Disabled | Alertmanager, Pushgateway, node-exporter |
| Retention | `--storage.tsdb.retention.time=3d`, `--storage.tsdb.retention.size=1GB`, 2 Gi PVC |
| Scrape / rule interval | 15 s |

## 1. Terraform: plan, apply, second plan

Plan against the running deployment (before Phase 7 was applied), monitoring only; the
API is unchanged:

```
  # module.monitoring.helm_release.grafana will be created
  # module.monitoring.helm_release.prometheus will be created
  # module.monitoring.kubernetes_namespace_v1.monitoring will be created
  # module.monitoring.kubernetes_secret_v1.grafana_admin will be created
Plan: 4 to add, 0 to change, 0 to destroy.
```

The password is a sensitive variable (`TF_VAR_grafana_admin_password`): in the plan the
Secret's data shows only as `data = (sensitive value)`.

First `scripts/deploy.sh` (app + monitoring in one apply; the API image also changed because
commit `8548f3d` added the `fraud_model_test_fraud_prediction_ratio` metric):

```
[deploy 11:41:47] Grafana admin password: from /home/reeba/.config/fraud-detection/grafana-admin-password
[deploy 11:42:51] terraform apply (image_tag=v1-8548f3d, model_version=1)
Plan: 4 to add, 1 to change, 0 to destroy.
module.monitoring.kubernetes_namespace_v1.monitoring: Creation complete after 0s [id=monitoring]
module.monitoring.kubernetes_secret_v1.grafana_admin: Creation complete after 0s [id=monitoring/grafana-admin]
module.fraud_api.kubernetes_deployment_v1.api: Modifications complete after 51s [id=fraud-detection/fraud-api]
module.monitoring.helm_release.prometheus: Creation complete after 2m46s [id=prometheus]
module.monitoring.helm_release.grafana: Creation complete after 8m31s [id=grafana]
Apply complete! Resources: 4 added, 1 changed, 0 destroyed.
[deploy 11:55:26] API ready: {"status":"ready","model_version":"1"}
[deploy 11:55:26] Prometheus ready: Prometheus Server is Ready.
[deploy 11:55:26] Grafana ready: {  "database": "ok",  "version": "13.4.0",  "commit": "e360c799eda31299e1a21c9c4054af28750ded35"}
[deploy 11:55:26] API http://192.168.58.2:30080 | Prometheus http://192.168.58.2:30090 | Grafana http://192.168.58.2:30030 (user admin)
```

The Grafana release took 8.5 min because the 500 MB Grafana image was pulled for the first time
(4 min 48 s). **Problem found:** the first Grafana pod restarted once: with no persistent volume
a fresh pod migrates its SQLite database at start, which at a 500m CPU limit took longer than the
chart's liveness probe allows (`Liveness probe failed ... connection refused`, then `Container
grafana failed liveness probe, will be restarted`). Fixed in Terraform with a startup probe
(`/healthz`, up to 5 min) and a 1-CPU limit (the request stays 50m); the next Grafana pod became
ready in under 50 s with 0 restarts.

After the fixes and the resizing (section 6), a second plan:

```
$ terraform plan -detailed-exitcode -var image_tag=v1-8548f3d -var model_version=1
No changes. Your infrastructure matches the configuration.
exit=0
```

Outputs (URLs come from Terraform):

```
grafana_dashboard_url = "http://192.168.58.2:30030/d/fraud-api/fraud-api"
grafana_url = "http://192.168.58.2:30030"
monitoring_charts = {
  "grafana" = "14.9.0"
  "prometheus" = "31.0.2"
}
prometheus_url = "http://192.168.58.2:30090"
service_url = "http://192.168.58.2:30080"
```

## 2. Prometheus targets: all UP

```
$ python scripts/prom_query.py --url http://192.168.58.2:30090 targets --require-job fraud-api=3 \
    --require-job kube-state-metrics=1 --require-job kubernetes-nodes-cadvisor --require-job prometheus --wait 120
JOB                          INSTANCE                                           POD                              HEALTH  LAST SCRAPE (UTC)  DURATION  ERROR
fraud-api                    10.244.0.30:8000                                   fraud-api-77c6d5cd86-88fjs       up      07:20:25               6 ms  -
fraud-api                    10.244.0.31:8000                                   fraud-api-77c6d5cd86-ph7hr       up      07:20:19              13 ms  -
fraud-api                    10.244.0.32:8000                                   fraud-api-77c6d5cd86-m8vq2       up      07:20:29               3 ms  -
kube-state-metrics           prometheus-kube-state-metrics.monitoring.svc:8080  -                                up      07:20:28               2 ms  -
kubernetes-nodes-cadvisor    fraud-detection                                    -                                up      07:20:21              62 ms  -
prometheus                   localhost:9090                                     -                                up      07:20:28               5 ms  -
6/6 active targets up
CHECK PASSED: all Prometheus targets up
```

One `fraud-api` target per pod, discovered through the Kubernetes API (pod label
`app.kubernetes.io/name=fraud-api` selects them, the `prometheus.io/*` annotations say port and
path). During the burst below the HPA added two pods and Prometheus scraped 5 targets
(`count(up{job="fraud-api"} == 1)` = 5) without any configuration change.

All rules loaded (`/api/v1/rules`):

```
fraud-api-alerts       alerting  FraudApiNoReadyPods                health=ok inactive
fraud-api-alerts       alerting  FraudApiHighServerErrorRate        health=ok inactive
fraud-api-alerts       alerting  FraudApiHighClientErrorRate        health=ok inactive
fraud-api-alerts       alerting  FraudApiHighLatencyP95             health=ok inactive
fraud-api-alerts       alerting  FraudPredictionRatioDrift          health=ok inactive
fraud-api-recording    recording fraud:predictions:increase1h       health=ok
fraud-api-recording    recording fraud:fraud_prediction_ratio:1h    health=ok
fraud-api-recording    recording fraud:fraud_prediction_ratio:5m    health=ok
fraud-api-recording    recording fraud:model_test_fraud_prediction_ratio health=ok
fraud-api-recording    recording fraud:predict_requests:rate5m      health=ok
```

## 3. Real traffic and PromQL results

`scripts/monitoring_traffic.sh` replays real `data/test.csv` rows (a new connection per request,
so all pods get traffic):

```
[2026-12-12T06:59:55Z] steady: load_test.py -c 2 -d 300
concurrency=2 keepalive=False duration=300.0s requests=12,702 errors=0 throughput=42.3 req/s
latency ms: p50=35.9 p95=85.0 p99=128.2 max=1629.4
[2026-12-12T07:04:34Z] burst: load_test.py -c 8 -d 120
concurrency=8 keepalive=False duration=120.2s requests=6,726 errors=0 throughput=55.9 req/s
latency ms: p50=121.3 p95=319.8 p99=430.9 max=617.2
[2026-12-12T07:06:26Z] invalid: load_test.py -c 1 -d 120 --invalid-every 5 --fail-on-error
concurrency=1 keepalive=False duration=120.0s requests=4,176 errors=0 throughput=34.8 req/s
latency ms: p50=25.9 p95=37.1 p99=57.6 max=255.5
invalid requests rejected with 422: 1,043
[2026-12-12T07:08:17Z] invalid done
```

(The logged start time is before `load_test.py` reads `test.csv`, about 20 s, so phases look
shorter than their `-d`.) The invalid requests are real rows with one defect each (negative
amount, type `PAYMENT`, misspelled field, missing field); all 1,043 were rejected with 422.

PromQL through the Prometheus HTTP API (`scripts/prom_query.py query --time`), evaluated at the
end of each phase over a 2-minute window:

| PromQL (2 m window) | steady @07:04:30 | burst @07:06:20 | invalid @07:08:15 |
|---|---|---|---|
| request rate: `sum(rate(fraud_api_requests_total{job="fraud-api",endpoint=~"/predict.*"}[2m]))` | 51.2 req/s | 59.5 req/s | 47.0 req/s |
| p95 latency: `histogram_quantile(0.95, sum by (le) (rate(fraud_api_request_duration_seconds_bucket{job="fraud-api",endpoint="/predict"}[2m])))` | 0.0698 s | **0.2772 s** | 0.0558 s |
| share by status: `sum by (status) (rate(...[2m])) / scalar(sum(rate(...[2m])))` | 200: 1.0 | 200: 1.0 | 200: 0.822, **422: 0.178** |
| fraud ratio: `sum(increase(fraud_predictions_total{label="Fraudulent"}[2m])) / sum(increase(fraud_predictions_total[2m]))` | 0.198% | 0.437% | 0.395% |
| API targets up: `count(up{job="fraud-api"} == 1)` | 5 | 5 | 5 |

The 422 share over the window (17.8%) is a little below the 20% sent because the window still
contains the last seconds of the burst. Over the whole hour:

```
fraud:fraud_prediction_ratio:1h          => 0.0037157   (live, 23,660 predictions)
fraud:model_test_fraud_prediction_ratio  => 0.0031169   (from model_info.json: (1639+88)/554082)
```

within 5x of the baseline, so `FraudPredictionRatioDrift` correctly stayed inactive. The
2-minute ratios vary (0.20-0.44%) because the base rate is ~0.3%: 2 minutes of traffic contain
only ~20 fraud predictions.

**Counter cross-check with the full test set.** After the alert test the API pods were new, so
their counters held only what `k8s_verify.sh --quick` sent: the full test set (554,082 rows) plus
220 single requests (a 20-row replay with half frauds, 200 latency probes):

```
sum by (label) (fraud_predictions_total{job="fraud-api"})
  label="Fraudulent" => 1738        (= 1,727 test-set TP+FP + 11 from the 220 extra requests)
  label="Legitimate" => 552564
ratio => 0.0031355   vs   fraud:model_test_fraud_prediction_ratio => 0.0031169
```

## 4. Alerts firing and clearing (real tests)

### FraudApiNoReadyPods: scale to 0 and back (`scripts/alert_test.sh`)

```
[07:11:37] before: 3 replicas, FraudApiNoReadyPods inactive, {"status":"ready","model_version":"1"}
[07:11:37] +0s  kubectl scale deploy/fraud-api --replicas=0
[07:11:37] +0s  FraudApiNoReadyPods: inactive
[07:12:05] +28s  FraudApiNoReadyPods: pending
[07:13:03] +86s  FraudApiNoReadyPods: firing
[07:13:01] +84s  API /ready while down: HTTP 000 (no connection: the Service has no endpoints)
[07:13:01] +84s  kubectl scale deploy/fraud-api --replicas=3
deployment "fraud-api" successfully rolled out
[07:13:14] +97s  fraud-api   3/3   3     3     19h
[07:13:14] +97s  FraudApiNoReadyPods: firing   (ready replicas: 3)
[07:13:41] +124s  FraudApiNoReadyPods: inactive   (ready replicas: 3)
[07:13:42] +125s  API: {"status":"ready","model_version":"1"}
ALERT TEST PASSED: FraudApiNoReadyPods fired with 0 ready pods and cleared after the restore
```

- pending after 28 s: kube-state-metrics reported 0 ready replicas at its next scrape;
  firing after the rule's `for: 1m`; cleared 27 s after the pods were ready (next scrape + rule
  evaluation).
- The two lines `07:13:03` / `07:13:01` are out of order because the WSL2 clock was stepped back
  ~2 s at that moment (the system journal: `12:13:00 systemd-resolved: Clock change detected.`);
  bash's elapsed-seconds counter moved back with it. The events happened in the printed order.
- The empty `ready replicas` values while scaled to 0 were a display bug in the script (empty
  jsonpath), fixed afterwards; it now prints 0.

### FraudApiHighLatencyP95: fired by the real burst

The 8-client burst saturated the API (p95 ~0.28 s). The alert went pending at 07:05:06 and fired
after its 5 minutes:

```
--- 07:10:13
  FraudApiHighClientErrorRate    pending  since 2026-12-12T07:08:06Z  value=9.303e-02
  FraudApiHighLatencyP95         pending  since 2026-12-12T07:05:06Z  value=2.3106e-01
--- 07:10:27
  FraudApiHighClientErrorRate    pending  since 2026-12-12T07:08:06Z  value=9.962e-02
  FraudApiHighLatencyP95         firing   since 2026-12-12T07:05:06Z  value=2.2649e-01
```

`FraudApiHighClientErrorRate` went pending from the 422s but never fired: its `for: 10m` is longer
than the 2-minute invalid phase. Both stayed active for a few minutes **after** the traffic ended
(07:08:17): their `[5m]` windows still contained the burst. That lag is inherent to windowed rules;
the `fraud:predict_requests:rate5m > 0.1` floor ends them once the window empties.

## 5. Grafana provisioned from code

```
== datasources
  Prometheus prometheus prometheus http://prometheus-server.monitoring.svc default
== datasource health
{"details":{"application":"Prometheus","features":{"rulerApiEnabled":false}},"message":"Successfully queried the Prometheus API.","status":"OK"}
== dashboards
  Fraud API fraud-api folder: Fraud Detection /d/fraud-api/fraud-api
  provisioned: True | panels: 15 | file: fraud-api.json
== anonymous access
  GET /api/dashboards/uid/fraud-api without login: HTTP 401
```

Every panel query of the committed dashboard JSON, run against Prometheus after the traffic
(`scripts/prom_query.py dashboard infra/terraform/modules/monitoring/dashboards/fraud-api.json`):

```
Ready replicas                                ready                             1 series  5
Scrape targets up                             up                                1 series  5
Scrape targets up                             discovered                        1 series  5
Model version                                 {{model_name}} v{{model_versio    1 series  1
Model version                                 {{image_tag}}                     1 series  5
Firing alerts                                 firing                            1 series  0
Fraud ratio (1 h) vs offline test set         live 1h                           1 series  0.00371572
Fraud ratio (1 h) vs offline test set         test set                          1 series  0.00311686
Request rate by endpoint                      {{endpoint}}                      3 series  1.10063713, 0.56284389, 15.6199768
/predict latency p50 / p95 / p99              p50                               1 series  0.01843363
/predict latency p50 / p95 / p99              p95                               1 series  0.04602340
/predict latency p50 / p95 / p99              p99                               1 series  0.04996281
Error rate (4xx / 5xx) on /predict            4xx                               1 series  0.19620496
Error rate (4xx / 5xx) on /predict            5xx                               1 series  0
Requests by status code                       {{status}}                        2 series  14.2187408, 3.06471708
Predictions per second by label               {{label}}                         2 series  0.02505072, 12.5302090
Fraud prediction ratio (5 min) vs test set    live (5 min)                      1 series  0.00382769
Fraud prediction ratio (5 min) vs test set    live (1 h)                        1 series  0.00371572
Fraud prediction ratio (5 min) vs test set    offline test set                  1 series  0.00311686
API pod CPU (cores)                           {{pod}}                           5 series  0.08660326, 0.06666012, 0.08602551, 0.08163323 ...
API pod CPU (cores)                           limit                             1 series  1
API pod memory (working set)                  {{pod}}                           5 series  183123968, 192036864, 177221632, 238419968 ...
API pod memory (working set)                  limit                             1 series  536870912
Replicas: desired vs ready                    desired                           1 series  5
Replicas: desired vs ready                    ready                             1 series  5
Replicas: desired vs ready                    HPA max                           1 series  5
Monitoring stack memory                       {{container}}                     4 series  39997440, 80191488, 21291008, 317599744
CHECK PASSED: every panel query returns data
```

## 6. Resources: the stack within budget

First measurement after deploy (`kubectl top pods -n monitoring --containers`): prometheus-server
74Mi, config reloader 17Mi, kube-state-metrics 24Mi, Grafana 245Mi and still starting, against a
first-guess Grafana limit of 320Mi (too tight) and a Prometheus limit of 512Mi (far too much for
~1,340 series). Resized: Prometheus 128Mi/384Mi, Grafana 192Mi/512Mi (requests/limits).

During the burst (60 s in, 5 API pods at 115% of the CPU target):

```
snapshot 2026-12-12T07:05:34Z (60 s into the burst)
$ kubectl top pods -n monitoring --containers
POD                                              NAME                                 CPU(cores)   MEMORY(bytes)
grafana-7785c8f95b-wj8dj                         grafana                              25m          292Mi
prometheus-kube-state-metrics-685cc5ccdc-zd6nw   kube-state-metrics                   1m           36Mi
prometheus-server-8fb45b4cc-zfb7t                prometheus-server                    9m           64Mi
prometheus-server-8fb45b4cc-zfb7t                prometheus-server-configmap-reload   1m           21Mi

$ kubectl top pods -n fraud-detection
NAME                         CPU(cores)   MEMORY(bytes)
fraud-api-77c6d5cd86-6w6xv   621m         184Mi
fraud-api-77c6d5cd86-d7b8r   588m         176Mi
fraud-api-77c6d5cd86-pxqtq   571m         192Mi
fraud-api-77c6d5cd86-r6hcr   557m         169Mi
fraud-api-77c6d5cd86-vm7ms   550m         231Mi

$ kubectl get hpa -n fraud-detection
NAME        REFERENCE              TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
fraud-api   Deployment/fraud-api   cpu: 115%/70%   3         5         5          19h

$ docker stats --no-stream fraud-detection
fraud-detection mem 3.127GiB / 6GiB cpu 313.90%
```

| Container | Used (burst) | Request | Limit |
|---|---|---|---|
| Grafana | 292Mi | 192Mi | 512Mi |
| prometheus-server | 64Mi | 128Mi | 384Mi |
| config reloader | 21Mi | 16Mi | 32Mi |
| kube-state-metrics | 36Mi | 48Mi | 96Mi |
| **Monitoring total** | **413Mi** | **384Mi** | **1,024Mi** (budget ~1.5 GB) |

Prometheus held 1,333 series with 3 API pods and 1,730 with 5 (`prometheus_tsdb_head_series`).
The whole Minikube node (API at 5 pods + monitoring + control plane) used 3.1 of its 6 GiB.

## 7. k8s_verify.sh checks monitoring (also in Jenkins)

`scripts/k8s_verify.sh --quick` (what the Jenkins Verify stage runs) now ends with:

```
=== 7. Monitoring: Prometheus scrapes every API pod ===
6/6 active targets up
CHECK PASSED: all Prometheus targets up
$ .venv/bin/python scripts/prom_query.py --url http://192.168.58.2:30090 query 'sum by (endpoint) (fraud_api_requests_total{job="fraud-api"})' --expect-positive
  endpoint="/ready" => 291
  endpoint="/health" => 143
  endpoint="/metrics" => 93
  endpoint="/model" => 1
  endpoint="/predict" => 20
  endpoint="/predict/batch" => 427
CHECK PASSED: result is positive
$ .venv/bin/python scripts/prom_query.py --url http://192.168.58.2:30090 query 'sum(kube_deployment_status_replicas_ready{namespace="fraud-detection",deployment="fraud-api"})' --expect-positive
  {} => 3
CHECK PASSED: result is positive
ALL CHECKS PASSED
```

(The `/predict/batch` count, 427 of the 555 batches just sent, and `/predict`, 20 of 220, are the
values at Prometheus' last scrape, up to 15 s before the run ended; the prediction counters in
section 3, read a minute later, contain all of them.)

## 8. terraform destroy, then one scripts/deploy.sh

Everything (API + monitoring) destroyed, then recreated by a single `scripts/deploy.sh`
(commit `e632fc4`, so the image `v1-e632fc4` was built as part of it):

```
##### BEFORE  07:21:16 UTC
$ terraform state list          (10 entries: data.kubernetes_nodes.all + 9 resources)
$ helm list -n monitoring
grafana   	monitoring	3	... deployed	grafana-14.9.0   	13.4.0
prometheus	monitoring	2	... deployed	prometheus-31.0.2	v3.16.0

##### DESTROY  07:21:18 UTC
$ terraform destroy -auto-approve -var image_tag=v1-8548f3d -var model_version=1
Plan: 0 to add, 0 to change, 9 to destroy.
module.monitoring.helm_release.grafana: Destruction complete after 0s
module.monitoring.helm_release.prometheus: Destruction complete after 7s
module.monitoring.kubernetes_namespace_v1.monitoring: Destruction complete after 6s
module.fraud_api.kubernetes_namespace_v1.this: Destruction complete after 13s
Destroy complete! Resources: 9 destroyed.
destroy took 35 s

##### AFTER DESTROY  07:21:53 UTC
$ kubectl get ns fraud-detection monitoring
Error from server (NotFound): namespaces "fraud-detection" not found
Error from server (NotFound): namespaces "monitoring" not found
$ kubectl get pv
No resources found
$ helm list -A
NAME	NAMESPACE	REVISION	UPDATED	STATUS	CHART	APP VERSION
$ terraform state list
(state entries: 0)
$ curl API / Prometheus / Grafana
  30080/ready -> 000
  30090/-/ready -> 000
  30030/api/health -> 000

##### RECREATE with one scripts/deploy.sh  07:21:56 UTC
[deploy 12:21:56] Grafana admin password: from /home/reeba/.config/fraud-detection/grafana-admin-password
[deploy 12:21:56] image fraud-api:v1-e632fc4 not found: building it from the current checkout
[deploy 12:22:02] loading fraud-api:v1-e632fc4 into minikube profile 'fraud-detection'
[deploy 12:22:26] terraform apply (image_tag=v1-e632fc4, model_version=1)
Plan: 9 to add, 0 to change, 0 to destroy.
module.fraud_api.kubernetes_deployment_v1.api: Creation complete after 23s [id=fraud-detection/fraud-api]
module.monitoring.helm_release.prometheus: Creation complete after 43s [id=prometheus]
module.monitoring.helm_release.grafana: Creation complete after 30s [id=grafana]
Apply complete! Resources: 9 added, 0 changed, 0 destroyed.
[deploy 12:24:27] API ready: {"status":"ready","model_version":"1"}
[deploy 12:24:27] Prometheus ready: Prometheus Server is Ready.
[deploy 12:24:27] Grafana ready: {  "database": "ok",  "version": "13.4.0",  ...}
deploy.sh exit=0, took 151 s

##### AFTER RECREATE  07:24:27 UTC
NAME                        READY   STATUS    RESTARTS   AGE
fraud-api-c98647d5f-2bbm5   1/1     Running   0          110s
fraud-api-c98647d5f-htjhn   1/1     Running   0          110s
fraud-api-c98647d5f-jz4rk   1/1     Running   0          110s
pod/grafana-7785c8f95b-frjth                         1/1     Running   0          33s
pod/prometheus-kube-state-metrics-685cc5ccdc-8mptf   1/1     Running   0          73s
pod/prometheus-server-8fb45b4cc-gblfn                2/2     Running   0          73s
persistentvolumeclaim/prometheus-server   Bound    pvc-78acd5ec-...   2Gi   RWO   standard
```

The destroy also deletes the Prometheus volume, so metric history starts again (expected: the
volume belongs to the release). Grafana came up with 0 restarts in 33 s on a fresh database
thanks to the startup probe (compare section 1). Cached images made the recreate 151 s instead
of the first install's 13.7 min.

The recreated stack, checked with the same `scripts/k8s_verify.sh --quick` Jenkins runs, plus
Grafana and rule checks through their APIs:

```
Scored 554,082 transactions via /predict/batch in 55.8s (9,930 tx/s)
CHECK PASSED: confusion matrix identical to offline test results in model_artifacts/model_info.json
6/6 active targets up
CHECK PASSED: all Prometheus targets up
CHECK PASSED: result is positive          (fraud_api_requests_total)
CHECK PASSED: result is positive          (ready replicas)
ALL CHECKS PASSED
grafana dashboard after recreate: provisioned True panels 15
rules after recreate: 10 loaded, health: ['ok']
```

## 9. Grafana screenshots to take

These need you in the browser. WSL2 runs in NAT mode here, so Windows cannot open the
Minikube IP (192.168.58.2); forward the two services to localhost (WSL forwards localhost
ports to Windows):

```bash
kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3000:80 &
kubectl -n monitoring port-forward --address 127.0.0.1 svc/prometheus-server 9090:80 &
cat ~/.config/fraud-detection/grafana-admin-password       # Grafana login: admin / this
scripts/monitoring_traffic.sh                               # ~10 min of real traffic first
```

The dashboards need data: the destroy test wiped the history, so run the traffic script and
take the Grafana shots during or right after it (time range "Last 30 minutes").

| # | Where | What it proves |
|---|---|---|
| 1 | http://localhost:9090/targets | Target health: 6/6 UP, `fraud-api` with one endpoint per pod (3, or 5 if the HPA scaled during the burst), `kube-state-metrics`, `kubernetes-nodes-cadvisor`, `prometheus` |
| 2 | http://localhost:9090/alerts | The 5 alert rules as code (expand one to show its expression and `for`) |
| 3 | http://localhost:9090/query, Graph tab, range 30m: `histogram_quantile(0.95, sum by (le) (rate(fraud_api_request_duration_seconds_bucket{job="fraud-api",endpoint="/predict"}[1m])))` | p95 from the raw histogram; the burst peak is visible |
| 4 | Grafana http://localhost:3000/d/fraud-api/fraud-api, whole dashboard (2 shots if it scrolls) | Dashboard provisioned from code (folder "Fraud Detection"), all panels with data |
| 5 | Same dashboard, "Traffic and latency" row | Request rate by endpoint; p50/p95/p99 with the dashed 100 ms threshold crossed in the burst; 4xx ~20% during the invalid phase, 5xx 0; requests by status (200, 422) |
| 6 | "Predictions" row | Predictions per second by label; fraud ratio 5 min / 1 h against the offline test-set line (~0.31%) |
| 7 | "Pods" row | API pod CPU and memory per pod with limits; replicas desired vs ready (HPA 3 -> 5 -> 3); monitoring stack memory |
| 8 | Hover the (i) next to a panel title, e.g. "Fraud ratio (1 h) vs offline test set" | Each panel carries its description |
| 9 | During `scripts/alert_test.sh` (API down ~1.5 min): Prometheus /alerts with **FraudApiNoReadyPods firing**, and the dashboard's "Ready replicas" (red 0) and "Firing alerts" (≥ 1) stats | A real alert firing; then the same page after the restore, back to inactive |
| 10 | Grafana: Connections, Data sources, Prometheus | Datasource provisioned from code (Grafana marks provisioned datasources as read-only) |

Stop the port-forwards afterwards with `kill %1 %2` (or close the terminal).
