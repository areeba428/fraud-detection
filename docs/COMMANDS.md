# Command cheat sheet

Every command needed to run, test, deploy and demo this project, grouped by phase. All of
them exist in this repository (scripts, README, Jenkinsfile). Run them from the repository
root with the venv active:

```bash
cd ~/fraud-detection && source .venv/bin/activate
```

**Runs on** says where the work happens:

- **Host**: WSL2 Ubuntu.
- **Docker**: a container on the host's Docker.
- **Minikube**: the `fraud-detection` cluster. Commands run from the host and act on, or send
  requests to, the cluster.
- **Jenkins**: the Jenkins service on http://localhost:8080.

Always pass `-p fraud-detection` to `minikube`. The default profile is a different cluster.

Fixed addresses on this machine:

| What | Address |
|---|---|
| Minikube IP (`minikube -p fraud-detection ip`) | 192.168.58.2 |
| API | NodePort 30080 |
| Prometheus | NodePort 30090 |
| Grafana | NodePort 30030 |
| MLflow | http://127.0.0.1:5000 (already running; never start a second one) |
| Jenkins | http://localhost:8080 |
| Local API | host port 8001 (8000 belongs to another project) |

---

## Phase 1: data, training, MLflow

Needs the MLflow server at http://127.0.0.1:5000 and `data/paysim_dataset.csv`.

| Command | What it does | Runs on |
|---|---|---|
| `python -m fraud_detection.data` | Keeps TRANSFER/CASH_OUT rows and writes a stratified 80/20 split to `data/train.parquet` and `data/test.csv` (~25 s). | Host |
| `python -m fraud_detection.train` | Tunes and trains both RandomForest experiments, evaluates them on the test set, logs to MLflow and registers `fraud-detector` (~1.5–2 h). | Host |
| `python -m fraud_detection.train --runs rf_class_weight_balanced` | Retrains only the named experiment and reuses the other's latest MLflow run. | Host |
| `python scripts/set_champion.py` | Points the alias `@champion` at the best registered version (by CV PR-AUC). | Host |
| `python scripts/set_champion.py --version 1` | Points `@champion` at a specific version. | Host |
| `python scripts/export_model.py` | Downloads `models:/fraud-detector@champion` into `./model_artifacts/`, which the API and the image use. | Host |

## Phase 2: FastAPI service

| Command | What it does | Runs on |
|---|---|---|
| `uvicorn app.main:app --host 127.0.0.1 --port 8001` | Runs the API locally. Docs at http://127.0.0.1:8001/docs, UI at http://127.0.0.1:8001/. | Host |
| `ruff check .` | Lints all Python code. | Host |
| `pytest -v` | Runs the 35 tests against the real model and real test rows (no mocks). | Host |
| `python scripts/replay_transactions.py -n 30 --fraud-share 0.5` | Sends 30 real test rows (half fraud) to `/predict` and prints prediction vs actual label. Add `--seed 42` to get the same rows every time. | Host |
| `python scripts/evaluate_api.py` | Scores the full test set (554,082 rows) through the API and prints the metrics, which must match Phase 1. | Host |

## Phase 3: Docker image

| Command | What it does | Runs on |
|---|---|---|
| `scripts/build_image.sh` | Builds `fraud-api:v<model_version>-<git sha>[-dirty]` and runs a smoke test inside the build. | Docker |
| `scripts/build_image.sh --print-tag` | Prints the tag the current commit would build, without building. | Host |
| `docker run -d --name fraud-api -p 8001:8000 "$(scripts/build_image.sh --print-tag)"` | Starts the image on host port 8001. | Docker |
| `curl http://127.0.0.1:8001/ready` | Readiness check: `{"status":"ready","model_version":"1"}`. | Host → Docker |
| `python scripts/replay_transactions.py --url http://127.0.0.1:8001 -n 30 --fraud-share 0.5` | Replays real rows against the container. | Host → Docker |
| `python scripts/evaluate_api.py --url http://127.0.0.1:8001` | Full test set through the container; must match Phase 1. | Host → Docker |
| `python scripts/load_test.py --url http://127.0.0.1:8001 -c 4 -d 45` | 45 s load test with 4 concurrent clients using real rows; prints throughput and latency percentiles. | Host → Docker |
| `docker rm -f fraud-api` | Stops and removes the local container. | Docker |

## Phase 4: Kubernetes (Minikube)

| Command | What it does | Runs on |
|---|---|---|
| `minikube start -p fraud-detection --driver=docker --cpus=4 --memory=6g --addons=metrics-server` | Creates or starts the project's own cluster. | Minikube |
| `docker update --cpus=4 fraud-detection` | Caps the Minikube container at 4 CPUs (WSL2 cannot do it through Minikube). | Docker |
| `minikube -p fraud-detection status` | Shows whether the cluster is running. | Minikube |
| `minikube -p fraud-detection ip` | Prints the node IP (192.168.58.2). | Minikube |
| `minikube -p fraud-detection image load fraud-api:<tag>` | Copies a local image into the cluster (`deploy.sh` does this for you). | Minikube |
| `kubectl -n fraud-detection get deploy,pods,svc,hpa -o wide` | Shows the Deployment, its pods, the Service and the autoscaler. | Minikube |
| `kubectl -n fraud-detection rollout status deploy/fraud-api` | Waits until a rollout is complete. | Minikube |
| `kubectl -n fraud-detection rollout restart deploy/fraud-api` | Restarts the pods one by one (zero downtime). | Minikube |
| `curl http://$(minikube -p fraud-detection ip):30080/ready` | Readiness check through the NodePort Service. | Host → Minikube |
| `scripts/k8s_verify.sh` | All 7 cluster checks: status, smoke, self-healing, rolling update under load, full test set, HPA, monitoring (~12 min). | Host → Minikube |
| `scripts/k8s_verify.sh --quick` | Status, smoke test (incl. UI), full test set, monitoring (~3 min). | Host → Minikube |
| `minikube stop -p fraud-detection` | Stops the cluster (keeps it). | Minikube |

`kubectl apply -f k8s/` and `kubectl delete -f k8s/` were for Phase 4 only. The `k8s/` YAML is
superseded by Terraform: do not apply it to the live namespace.

## Phase 5: Terraform

| Command | What it does | Runs on |
|---|---|---|
| `scripts/deploy.sh` | Builds the current commit's image if missing, loads it into Minikube, runs `terraform apply` (API and monitoring) and smoke-tests API, Prometheus and Grafana. | Host → Minikube |
| `scripts/deploy.sh v1-9252be1` | Same, for a specific image tag. | Host → Minikube |
| `terraform -chdir=infra/terraform init -reconfigure -backend-config=path=$HOME/.local/state/fraud-detection/terraform.tfstate` | Connects Terraform to the shared state outside the repo (`deploy.sh` runs this for you). | Host |
| `terraform -chdir=infra/terraform output` | Prints the URLs, image tag, model version and chart versions. | Host |
| `terraform -chdir=infra/terraform output -raw service_url` | Prints only the API URL. | Host |
| `terraform -chdir=infra/terraform plan -var image_tag=v1-9252be1 -var model_version=1` | Shows what would change, without changing anything. | Host |
| `terraform -chdir=infra/terraform fmt -check -recursive` | Checks Terraform formatting (CI runs it). | Host |
| `terraform -chdir=infra/terraform validate` | Checks the configuration is valid (CI runs it). | Host |
| `terraform -chdir=infra/terraform destroy -var image_tag=v1-9252be1 -var model_version=1` | Removes everything Terraform created (API and monitoring). `scripts/deploy.sh` recreates it. | Host → Minikube |

## Phase 6: Jenkins CI/CD

| Command | What it does | Runs on |
|---|---|---|
| `git push origin main` | Publishes a commit. Jenkins polls GitHub every 2 min and runs the 9-stage pipeline: checkout, deps, lint, export model, tests, build, container smoke test, deploy, verify. | Host → Jenkins |
| `scripts/jenkins_job.sh` | Creates or updates the Jenkins job from `ci/jenkins/fraud-detection.xml` (job as code). | Jenkins |
| `scripts/jenkins_job.sh --build` | Same, and starts a build now. | Jenkins |
| `python scripts/make_ui_sample.py` | Writes the UI's sample of 400 real test rows (Jenkins runs it in Export model). | Host / Jenkins |

Pipeline pages (log in as `reeba`):

- Stage graph: http://localhost:8080/job/fraud-detection/&lt;n&gt;/stages
- Console log: http://localhost:8080/job/fraud-detection/&lt;n&gt;/console

## Phase 7: Monitoring (Prometheus + Grafana)

| Command | What it does | Runs on |
|---|---|---|
| `terraform -chdir=infra/terraform output prometheus_url grafana_url grafana_dashboard_url` | Prints the monitoring URLs. | Host |
| `kubectl -n monitoring get pods` | Shows Prometheus, kube-state-metrics and Grafana pods. | Minikube |
| `python scripts/prom_query.py --url http://192.168.58.2:30090 targets` | Lists every scrape target and checks they are all up. | Host → Minikube |
| `python scripts/prom_query.py --url http://192.168.58.2:30090 alerts` | Lists pending or firing alerts. | Host → Minikube |
| `python scripts/prom_query.py --url http://192.168.58.2:30090 query '<PromQL>'` | Runs any PromQL query (examples in README, "PromQL examples"). | Host → Minikube |
| `python scripts/prom_query.py --url http://192.168.58.2:30090 dashboard infra/terraform/modules/monitoring/dashboards/fraud-api.json` | Runs every Grafana panel's query against Prometheus and checks each returns data. | Host → Minikube |
| `scripts/monitoring_traffic.sh` | Sends real test-set traffic in 3 phases (steady 5 min, burst 2 min, invalid 2 min) for the graphs. | Host → Minikube |
| `python scripts/load_test.py --url http://192.168.58.2:30080 -c 4 -d 60 --invalid-every 10` | Load test where every 10th request is invalid (expects 422). | Host → Minikube |
| `scripts/alert_test.sh` | Scales the API to 0 and waits for the `FraudApiNoReadyPods` alert to fire, then restores it and waits for the alert to clear. **The API is down for ~2 min.** | Host → Minikube |
| `kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3000:80` | Makes Grafana reachable from Windows at http://localhost:3000 (user `admin`). | Host → Minikube |
| `kubectl -n monitoring port-forward --address 127.0.0.1 svc/prometheus-server 9090:80` | Makes Prometheus reachable from Windows at http://localhost:9090. | Host → Minikube |
| `cat ~/.config/fraud-detection/grafana-admin-password` | Shows the Grafana admin password (do not put it on a slide). | Host |

## Phase 8: Web UI

| Command | What it does | Runs on |
|---|---|---|
| `python scripts/make_ui_sample.py` | Writes `app/static/sample_transactions.json`: 300 legitimate and 100 fraud rows from `data/test.csv`, `random_state=42`. | Host |
| `pytest -v tests/test_ui.py` | The 11 UI tests: page, assets, no external resources, every sample row equals its `test.csv` row. | Host |
| `kubectl -n fraud-detection port-forward --address 127.0.0.1 svc/fraud-api 8090:80` | Makes the UI reachable from Windows at http://localhost:8090/. | Host → Minikube |

---

## Demo script (10 minutes)

### Before the demo (not timed)

Run these in a WSL terminal:

```bash
cd ~/fraud-detection && source .venv/bin/activate
minikube -p fraud-detection status                    # must say host/kubelet/apiserver Running
```

Then open two **more** terminals and leave them running:

```bash
kubectl -n fraud-detection port-forward --address 127.0.0.1 svc/fraud-api 8090:80     # UI
```
```bash
kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3000:80            # Grafana
```

In the Windows browser, open these tabs and log in:

- http://localhost:8080 (Jenkins, as `reeba`)
- http://localhost:3000/d/fraud-api/fraud-api (Grafana, as `admin`)
- http://localhost:8090/ (UI)
- http://127.0.0.1:5000 (MLflow)

The expected outputs below were recorded on this machine on 2026-12-12. Pod names, ages,
timestamps, latencies and the image tag will differ (the tag is `v1-` plus the deployed commit,
so it changes after every pipeline run). Metrics, counts and labels will not.

### 0:00 Start a pipeline run first (it takes ~4–8 min and finishes during the demo)

```bash
scripts/jenkins_job.sh --build
```
Expected:
```
Job fraud-detection updated from ci/jenkins/fraud-detection.xml: http://localhost:8080/job/fraud-detection/
Build queued.
```
Say: the job itself is code. This run will lint, test with the real model, build the image,
deploy it with Terraform while sending live traffic, and fail if the metrics differ from the
reference.

### 0:30 The deployment, created by Terraform

```bash
terraform -chdir=infra/terraform output
```
Expected (abridged):
```
grafana_url = "http://192.168.58.2:30030"
image = "fraud-api:v1-<git sha>"
model_version = "1"
monitoring_charts = { "grafana" = "14.9.0", "prometheus" = "31.0.2" }
prometheus_url = "http://192.168.58.2:30090"
service_url = "http://192.168.58.2:30080"
```

```bash
kubectl -n fraud-detection get deploy,pods,svc,hpa -o wide
```
Expected:
```
deployment.apps/fraud-api   3/3     3            3   ...   fraud-api:v1-<git sha>
pod/fraud-api-569946c497-9vmcd   1/1     Running   0   ...
pod/fraud-api-569946c497-df8v7   1/1     Running   0   ...
pod/fraud-api-569946c497-vz4pf   1/1     Running   0   ...
service/fraud-api   NodePort   10.101.174.37   <none>   80:30080/TCP
horizontalpodautoscaler.autoscaling/fraud-api   Deployment/fraud-api   cpu: 0%/70%   3   5   3
```
Say: the image tag is model version plus git commit (`v1-` and the commit `git log --oneline -1` shows). There are 3 replicas, and the HPA scales
from 3 to 5 at 70% CPU.

### 1:30 The API scores real held-out transactions

```bash
curl http://$(minikube -p fraud-detection ip):30080/ready
```
Expected: `{"status":"ready","model_version":"1"}`

```bash
python scripts/replay_transactions.py --url http://$(minikube -p fraud-detection ip):30080 -n 10 --fraud-share 0.5 --seed 42
```
Expected (the same 10 rows every time with `--seed 42`):
```
  # type             amount actual      predicted    p(fraud)      ms
  1 CASH_OUT       2,504.15 Legitimate  Legitimate     0.0000  ...
  2 CASH_OUT   9,977,761.00 Fraudulent  Fraudulent     1.0000  ...
  3 CASH_OUT     168,536.69 Legitimate  Legitimate     0.0009  ...
  4 CASH_OUT     163,294.34 Fraudulent  Fraudulent     0.9999  ...
  5 CASH_OUT     105,359.25 Legitimate  Legitimate     0.0007  ...
  6 CASH_OUT   2,108,589.50 Fraudulent  Fraudulent     1.0000  ...
  7 CASH_OUT     876,038.94 Legitimate  Legitimate     0.0000  ...
  8 CASH_OUT      43,928.31 Fraudulent  Fraudulent     1.0000  ...
  9 TRANSFER       1,996.17 Fraudulent  Fraudulent     1.0000  ...
 10 CASH_OUT     138,699.33 Legitimate  Legitimate     0.0022  ...

Accuracy: 10/10 = 100.00%  (model v1)
Actual fraud: 5  caught: 5  missed: 0  false alarms: 0
```

### 2:30 The web UI (browser tab http://localhost:8090/)

1. Click **Load random real transaction**, then **Predict**. The page shows the prediction,
   the fraud probability against the 0.5 threshold, the row's actual label, "correct?",
   latency and model v1.
2. Repeat 3–4 times. The session counters (predictions, correct, frauds caught) go up.
3. Change **amount** to `-5` and click **Predict**. The page shows the API's 422 error:
   `amount: Input should be greater than or equal to 0`, and the field is marked.

Say: the rows are a seeded sample of the real test split, not invented, and a test checks every
one of them against `data/test.csv`.

### 4:00 Proof the deployed model equals the trained model (full test set, ~40–70 s)

```bash
python scripts/evaluate_api.py --url http://$(minikube -p fraud-detection ip):30080 \
    --check-against model_artifacts/model_info.json --reference CLAUDE.md
```
Expected:
```
API http://192.168.58.2:30080: {'status': 'ready', 'model_version': '1'}
Scored 554,082 transactions via /predict/batch in 67.3s (8,235 tx/s)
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
/predict latency over 200 sequential requests: p50=65.4 ms  p95=168.2 ms  p99=211.4 ms
```
While it runs, show MLflow (http://127.0.0.1:5000): the `fraud-detection` experiment, the run
`rf_class_weight_balanced`, and model `fraud-detector` v1 with alias `@champion`.

### 5:30 Monitoring

```bash
python scripts/prom_query.py --url http://192.168.58.2:30090 targets
```
Expected:
```
JOB                          INSTANCE                                           POD                          HEALTH ...
fraud-api                    10.244.0.45:8000                                   fraud-api-569946c497-df8v7   up     ...
fraud-api                    10.244.0.46:8000                                   fraud-api-569946c497-9vmcd   up     ...
fraud-api                    10.244.0.47:8000                                   fraud-api-569946c497-vz4pf   up     ...
kube-state-metrics           prometheus-kube-state-metrics.monitoring.svc:8080  -                            up     ...
kubernetes-nodes-cadvisor    fraud-detection                                    -                            up     ...
prometheus                   localhost:9090                                     -                            up     ...
6/6 active targets up
CHECK PASSED: all Prometheus targets up
```

```bash
python scripts/prom_query.py --url http://192.168.58.2:30090 alerts
```
Expected: `  (no pending or firing alerts)`

```bash
python scripts/prom_query.py --url http://192.168.58.2:30090 query 'fraud:model_test_fraud_prediction_ratio'
```
Expected:
```
PromQL: fraud:model_test_fraud_prediction_ratio
  __name__="fraud:model_test_fraud_prediction_ratio" => 0.003116867178504265
```
Say: that is (TP+FP)/n from the test set. The dashboard compares the live fraud-prediction
ratio with it, to spot drift.

Then switch to the Grafana tab. The traffic from the last few minutes (replay, UI, full test
set, Jenkins' rollout load) appears in the request-rate, latency and prediction panels.

### 7:00 The pipeline run (Jenkins tab)

Open http://localhost:8080/job/fraud-detection/ and the newest build's **stages** page
(`/job/fraud-detection/<n>/stages`). Expected when it finishes (build #9 for comparison):

| Stage | Result |
|---|---|
| Checkout, Install deps, Static checks, Export model, Unit tests | success |
| Build image, Container smoke test | success |
| Deploy, Verify | success |

In the console log, show these lines:
```
concurrency=1 keepalive=False duration=95.3s requests=2,388 errors=0 throughput=25.0 req/s
CHECK PASSED: 6 metrics identical to the reference in CLAUDE.md
Finished: SUCCESS
```
Say: the requests and errors line is live traffic sent while Kubernetes replaced the pods: zero
failed requests. If it is still running, open the console and show the stage it is in.

### 8:30 Tests and code quality (if time allows)

```bash
ruff check . && pytest -q
```
Expected:
```
All checks passed!
35 passed, 1 warning in ~17s
```

### 9:30 Questions

Optional, if asked about self-healing or alerts (takes longer than the demo slot):

- `scripts/k8s_verify.sh`: self-healing, rolling update and HPA checks (~12 min).
- `scripts/alert_test.sh`: the alert fires and clears (~3 min, API down for ~2 min).
