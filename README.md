# Real-Time Fraud Detection System (MLOps)

RandomForest fraud detector trained on PaySim, tracked in MLflow, served by
FastAPI, and deployed to Minikube with Terraform. Jenkins handles CI/CD and
Prometheus/Grafana handle monitoring.

## Phase 1: data preparation, training, MLflow tracking

Prerequisites: venv activated, MLflow server running at http://127.0.0.1:5000,
dataset at `data/paysim_dataset.csv` (not committed).

```bash
# 1. Filter to TRANSFER/CASH_OUT, stratified 80/20 split
#    -> data/train.parquet, data/test.csv  (~25 s)
python -m fraud_detection.data

# 2. Tune (RandomizedSearchCV on a 500K training subsample), train on the full
#    training set, evaluate on the test set, log to MLflow, register the best
#    model as "fraud-detector" with alias @champion  (~1.5-2 h on 4 CPU cores)
python -m fraud_detection.train
```

Run both commands from the repository root. Override settings with environment
variables (`MLFLOW_TRACKING_URI`, `MLFLOW_EXPERIMENT_NAME`, `N_ITER`, `DATA_DIR`).

The model's input is `fraud_detection.features.build_features(df)`, which turns raw
transaction columns into the 10 model features. The API reuses the same function.

## Phase 2: FastAPI prediction service

```bash
python scripts/set_champion.py      # alias @champion -> best version (by CV PR-AUC)
python scripts/export_model.py      # models:/fraud-detector@champion -> ./model_artifacts/
uvicorn app.main:app --host 127.0.0.1 --port 8001    # docs: http://127.0.0.1:8001/docs
pytest -v                           # real model + real test rows, no mocks
python scripts/replay_transactions.py -n 30 --fraud-share 0.5
python scripts/evaluate_api.py      # full test set through the API (must match Phase 1)
```

Endpoints: `POST /predict`, `POST /predict/batch` (max 1000), `GET /health` (liveness),
`GET /ready` (model loaded), `GET /metrics` (Prometheus), `GET /model`.

Environment variables: `MODEL_PATH` (default `./model_artifacts`), `DECISION_THRESHOLD`
(0.5), `MAX_BATCH_SIZE` (1000), `MODEL_N_JOBS` (1), `LOG_LEVEL` (INFO).
Run one uvicorn worker per container; Prometheus counters live in process memory.

## Phase 3: Docker image

The image serves the exported model in `model_artifacts/` (run `scripts/export_model.py`
first). It contains only `app/`, `fraud_detection/`, `model_artifacts/` and the runtime
dependencies from `requirements-api.txt`. MLflow is not installed in the image: the
model is loaded with skops directly, and a test proves the predictions are identical
to `mlflow.sklearn.load_model`.

```bash
scripts/build_image.sh                  # builds fraud-api:v<model_version>-<git sha>[-dirty]
scripts/build_image.sh --print-tag      # only print the tag (used by CI)

docker run -d --name fraud-api -p 8001:8000 "$(scripts/build_image.sh --print-tag)"
curl http://127.0.0.1:8001/ready

python scripts/replay_transactions.py --url http://127.0.0.1:8001 -n 30 --fraud-share 0.5
python scripts/evaluate_api.py --url http://127.0.0.1:8001     # must match Phase 1
python scripts/load_test.py --url http://127.0.0.1:8001 -c 4 -d 45

docker rm -f fraud-api                  # stop and remove
```

- The tag gets `-dirty` if the image's input files have uncommitted changes. Commit, then rebuild for a clean tag.
- Host port 8001 maps to container port 8000 (host port 8000 is used by another project).
- The container runs as non-root uid 10001. The same environment variables as Phase 2
  apply, e.g. `docker run -e DECISION_THRESHOLD=0.4 ...`.
- `docker build` runs a smoke test that loads the real model and scores its saved input
  example, so a broken image fails at build time.

### Phase 3 measurements (basis for the Kubernetes resources)

Container `fraud-api:v1-4392fb1` on the WSL2 laptop, measured with `docker stats`,
`scripts/load_test.py` and `scripts/evaluate_api.py`:

| Measurement | Result |
|---|---|
| Image size | 592 MB unpacked, 134 MB compressed |
| Startup (`docker run` -> `/ready` 200) | 7.3 s / 10.1 s / 8.2 s |
| Idle | 0.2% CPU, 166 MiB |
| 1 client, `/predict` | 18.6 req/s, p50 49.6 ms, p95 80.0 ms, p99 105.7 ms, CPU avg 92%, 177 MiB |
| 4 clients | 15.2 req/s, p50 257 ms, p95 402 ms (requests queue: one inference at a time) |
| 8 clients | 14.4 req/s, p50 571 ms, p95 804 ms, max 181 MiB |
| Full test set via `/predict/batch` | 9,500 tx/s, CPU avg 79%, max 178 MiB; metrics identical to Phase 1 |

Conclusions: one pod uses about one CPU core and handles about 18 req/s at p95 80 ms.
Scale with replicas, not bigger pods. Memory is flat at about 180 MiB.

## Phase 4: Kubernetes (Minikube)

> **Superseded by Terraform (Phase 5).** The YAML in `k8s/` is kept as a readable
> reference and for the Phase 4 evidence only. The live deployment is created by
> `infra/terraform` via `scripts/deploy.sh`. Do not `kubectl apply -f k8s/` against
> the Terraform-managed namespace, because Terraform would see that as drift.

Manifests in `k8s/` (applied in file order):

| File | Object | Key settings |
|---|---|---|
| `00-namespace.yaml` | Namespace `fraud-detection` | |
| `01-configmap.yaml` | ConfigMap `fraud-api-config` | the API's environment variables |
| `02-deployment.yaml` | Deployment `fraud-api` | 3 replicas; requests 500m CPU / 256Mi, limits 1 CPU / 512Mi; startup probe on `/ready` (60 s budget), readiness on `/ready`, liveness on `/health`; RollingUpdate maxUnavailable 0 / maxSurge 1; non-root uid 10001, read-only root filesystem; 5 s preStop delay |
| `03-service.yaml` | Service `fraud-api` (NodePort) | port 80 -> container port `http` (8000), nodePort 30080 |
| `04-hpa.yaml` | HorizontalPodAutoscaler | CPU target 70% of the request, min 3, max 5 |

Why HPA max = 5: 5 pods × 512Mi memory limit = 2.5 GiB, so even at their limits the
API pods use under half of the 6 GB node. That leaves about 1 GB for Kubernetes
itself and about 2.5 GB for Prometheus and Grafana in Phase 7. The CPU requests
(5 × 0.5 = 2.5 cores) also fit in the node's 4 CPUs.

Prometheus (Phase 7): pods and the Service carry `prometheus.io/scrape|port|path`
annotations, `app.kubernetes.io/*` labels, and a named port `http` for a ServiceMonitor.

```bash
# Separate Minikube profile, so other clusters (profile "minikube") stay untouched
minikube start -p fraud-detection --driver=docker --cpus=4 --memory=6g --addons=metrics-server
docker update --cpus=4 fraud-detection        # WSL2: minikube cannot set the CPU cap itself
minikube -p fraud-detection image load fraud-api:v1-4392fb1

kubectl apply -f k8s/                          # Phase 4 validation only (superseded: use scripts/deploy.sh)
kubectl -n fraud-detection rollout status deploy/fraud-api
curl http://$(minikube -p fraud-detection ip):30080/ready

scripts/k8s_verify.sh            # all checks -> docs/phase4-evidence.md (~13 min)
scripts/k8s_verify.sh --quick    # status, smoke test, full test set only (~3 min)

kubectl delete -f k8s/           # remove (Phase 5 will own these objects)
minikube stop -p fraud-detection
```

Changing the ConfigMap does not restart pods, because env vars are read at start.
Run `kubectl -n fraud-detection rollout restart deploy/fraud-api` after changing it
(Phase 5 automates this with a config checksum annotation).

### Kubernetes objects in one minute (viva notes)

- **Pod**: the smallest unit Kubernetes runs. Here it is one container (our API)
  with its own IP. Pods are disposable: if one dies, nothing brings that same pod back.
- **ReplicaSet**: keeps a fixed number of identical pods running. If a pod is deleted
  or crashes, it creates a new one (self-healing). You rarely create it directly.
- **Deployment**: manages ReplicaSets so you can change the app safely. A change to the
  pod template (new image, new env) creates a new ReplicaSet and shifts pods from the
  old one to the new one step by step (rolling update), and you can roll back.
  Deployment -> ReplicaSet -> Pods.
- **Service**: a stable name and virtual IP (`fraud-api.fraud-detection.svc`) in front
  of the changing set of *ready* pods, selected by label. It load-balances per
  connection. NodePort also exposes it on the node (port 30080).
- **HorizontalPodAutoscaler (HPA)**: every 15 s it reads pod CPU from metrics-server
  and sets the Deployment's replica count: desired = ceil(current × actual% / target%),
  kept between min and max. Scale-down waits for a stabilization window to avoid flapping.
- **ConfigMap**: key-value configuration injected into pods as env vars, so the same
  image runs with different settings.
- **Probes**: *startup* (has it finished starting?), *readiness* (should it get traffic
  now?), *liveness* (is it stuck, so restart it?).

## Phase 5: Infrastructure as Code (Terraform)

Everything in the cluster is created by Terraform. `scripts/deploy.sh` is the single
deploy entry point (Jenkins calls it in Phase 6).

```bash
scripts/deploy.sh v1-31ac4d3   # deploy a specific image tag
scripts/deploy.sh              # deploy the tag the current commit builds to (builds it if missing)

# The state lives outside the repo (shared with the Jenkins workspace); deploy.sh runs this init.
terraform -chdir=infra/terraform init -reconfigure \
  -backend-config=path=$HOME/.local/state/fraud-detection/terraform.tfstate
terraform -chdir=infra/terraform output                  # URL, image tag, model version
terraform -chdir=infra/terraform plan -var image_tag=v1-31ac4d3 -var model_version=1
terraform -chdir=infra/terraform destroy -var image_tag=v1-31ac4d3 -var model_version=1
```

Evidence: [docs/phase5-evidence.md](docs/phase5-evidence.md) and
[docs/phase5-k8s-verify.md](docs/phase5-k8s-verify.md).

### Architecture

```
infra/terraform/
├── versions.tf               Terraform >= 1.9; providers pinned: kubernetes 3.6.0, helm 3.3.0
├── providers.tf              both providers use ~/.kube/config, context "fraud-detection"
├── variables.tf              all inputs, with validation (tag format, replicas, quantities, ...)
├── main.tf                   module "fraud_api" (+ module "monitoring" in Phase 7)
├── outputs.tf                service_url, node port, cluster DNS, image, image_tag, model_version
├── terraform.tfvars.example  commented overrides (copy to terraform.tfvars, gitignored)
├── .terraform.lock.hcl       exact provider builds + checksums (committed)
└── modules/fraud-api/        kubernetes_namespace_v1, kubernetes_config_map_v1,
                              kubernetes_deployment_v1, kubernetes_service_v1,
                              kubernetes_horizontal_pod_autoscaler_v2
```

The module uses the same settings and labels as `k8s/`. It adds three things the YAML could not do:

- **Config checksum.** The pod template carries `checksum/config` = sha256 of the ConfigMap
  data. Changing a setting (e.g. `-var log_level=DEBUG`) changes the template, so `apply`
  performs a rolling update automatically. No manual `rollout restart` is needed.
- **The HPA owns the replica count.** `lifecycle.ignore_changes = [spec[0].replicas]`, so
  Terraform does not reset the HPA's choice on every apply. The restart annotation that
  `kubectl rollout restart` adds is ignored the same way.
- **Guard rails.** Validation rejects bad inputs, and preconditions check that the image tag
  matches the model version (`v<model_version>-...`) and that
  `max_replicas x memory_limit <= memory_budget_mib` (5 x 512Mi = 2.5 GiB).

**Deploy flow** (`scripts/deploy.sh <tag>`):

```
build image (if missing, scripts/build_image.sh)
  -> read model version from the image label fraud.model.version
  -> minikube image load
  -> terraform init -> validate -> apply -var image_tag -var model_version
       (apply waits for the Deployment rollout to finish)
  -> smoke test GET /ready on the service_url output
```

A new image tag changes only the Deployment's pod template. Kubernetes then replaces
pods one at a time (maxUnavailable 0, maxSurge 1, readiness probe, preStop delay).
Phase 5 evidence: 0 failed of 3,048 requests during such a deploy.

### Terraform in one minute (viva notes)

- **`terraform init`**: downloads the providers (kubernetes, helm) pinned in
  `.terraform.lock.hcl`, sets up the modules and the state backend. Run it once per
  checkout, and again after changing providers or modules.
- **`terraform plan`**: reads the real cluster, compares it with the configuration and the
  state, and prints exactly what it would create (`+`), change (`~`) or destroy (`-`). It
  changes nothing. If the plan says "No changes", reality matches the code (idempotency).
- **`terraform apply`**: makes those changes in dependency order (namespace -> ConfigMap,
  Service -> Deployment -> HPA) and records the result in the state.
- **`terraform destroy`**: deletes everything recorded in the state, in reverse order.
- **State file (`terraform.tfstate`)**: Terraform's record of which real objects it manages
  (their IDs and last known attributes). It maps `module.fraud_api.kubernetes_deployment_v1.api`
  to the Deployment `fraud-detection/fraud-api`. Without it, Terraform would not know these
  objects belong to it. It can contain sensitive values, so it is **not committed** (gitignored).

**Why a team would use remote state with locking.** Local state lives on one laptop. If two
people (or Jenkins and a person) run `apply` at the same time, or each has a different
copy of the state, they overwrite each other's changes or Terraform loses track of
resources. A **remote backend** (e.g. S3 + DynamoDB, Azure Blob, GCS, Terraform Cloud) keeps
one shared, backed-up, access-controlled state. **Locking** makes a second `apply` wait
until the first finishes. For this single-developer project on a local Minikube, local
state is enough. In Phase 6 the state moved out of the repo to
`~/.local/state/fraud-detection/terraform.tfstate` (`backend "local"` + `-backend-config`), so
the Jenkins workspace and a terminal checkout use the **same** state file; Jenkins'
`disableConcurrentBuilds()` plus Terraform's local lock file prevent two applies at once.

## Phase 6: CI/CD with Jenkins

Every push to `main` is tested, built, deployed and verified automatically by the native
Jenkins on this machine (http://localhost:8080). The job is defined in code:
[Jenkinsfile](Jenkinsfile) (the pipeline) and
[ci/jenkins/fraud-detection.xml](ci/jenkins/fraud-detection.xml) (the job: Pipeline from
SCM, GitHub `main`, `pollSCM H/2 * * * *`).

```bash
scripts/jenkins_job.sh            # create the job, or update it from the XML (REST API)
scripts/jenkins_job.sh --build    # ... and start a build now
```

The API token lives in `~/.config/fraud-detection/jenkins-auth` (`user:token`, mode 600),
never in Git; the public repo needs no Git credentials.

### Pipeline

```
 git push (main)
      |   Jenkins polls GitHub every 2 min
      v
 +----------+   +--------------+   +---------------+   +--------------+   +------------+
 | Checkout |-->| Install deps |-->| Static checks |-->| Export model |-->| Unit tests |
 +----------+   | cached venv  |   | ruff, bash -n |   | MLflow       |   | pytest,    |
                | (by req hash)|   | tf fmt/valid. |   | @champion    |   | real model |
                +--------------+   +---------------+   +--------------+   +------------+
                                                                                |
      +-------------------------------------------------------------------------+
      v
 +-------------+   +----------------------+   +--------------------+   +--------------------+
 | Build image |-->| Container smoke test |-->| Deploy             |-->| Verify             |
 | v<model>-   |   | docker run, /ready,  |   | deploy.sh =        |   | k8s_verify --quick |
 | <git sha>   |   | 20k stratified rows, |   | terraform apply,   |   | full test set ==   |
 | (no -dirty) |   | PR-AUC >= 0.95       |   | live load: 0 errors|   | CLAUDE.md metrics  |
 +-------------+   +----------------------+   +--------------------+   +--------------------+
   any failure before Deploy -> nothing is deployed; the running version keeps serving
   post (always): archive reports/, JUnit results, remove the smoke-test container
```

Evidence (automatic trigger, green rollout with 0 failed requests, a broken commit stopped
before deploy, revert back to green): [docs/phase6-evidence.md](docs/phase6-evidence.md).

### Setup on this machine (done once)

- Jenkins (Debian package, 2.580.2) already existed with other jobs; it was not reinstalled.
  All plugins the pipeline uses were already installed (workflow-aggregator, git, junit,
  timestamper, credentials-binding, ...).
- A systemd override runs Jenkins as the project user with a 1 GB heap
  (`/etc/systemd/system/jenkins.service.d/override.conf`: `User=reeba`, `Group=reeba`,
  `JAVA_OPTS=... -Xms256m -Xmx1g`), and `/var/lib/jenkins`, `/var/cache/jenkins` and
  `/var/log/jenkins` were chowned to that user.

### CI/CD in one minute (viva notes)

- **CI vs CD.** CI (continuous integration): every commit is linted, tested and built, so
  broken code is caught minutes after the push. CD (continuous deployment): a commit that
  passes every check goes to the cluster with no manual step.
- **Why this stage order.** Cheap, fast checks first (lint 1 s, tests about 15 s); expensive
  ones (image build, real container, deploy) only if those pass. Everything that can reject
  a commit runs **before** Deploy; Verify then proves the deployed service reproduces the
  offline results exactly (the same 554,082 rows, the same confusion matrix).
- **Why pollSCM, not a webhook.** A GitHub webhook needs GitHub to reach Jenkins over the
  internet; this Jenkins is on a laptop behind NAT. Polling every 2 minutes needs only
  outbound HTTPS. `H` spreads polls across jobs instead of all at :00.
- **Why Jenkins runs as the project user.** The pipeline needs Docker, the Minikube profile,
  kubectl, the Terraform state and the data, all owned by `reeba`. Trade-off: the Jenkins
  process (and any pipeline it runs) can do anything this user can, including Docker, which
  is root-equivalent. Acceptable on a single-user laptop with a login-protected Jenkins;
  on a shared server you would use a dedicated agent with only the access it needs.
- **Zero-downtime deploy.** Terraform only changes the image tag; Kubernetes does a rolling
  update (maxUnavailable 0, maxSurge 1, readiness probe on `/ready`, preStop delay), and the
  pipeline sends real traffic during it with `--fail-on-error`.
- **Rollback.** The image tag is `v<model version>-<git sha>`, so every running version maps to
  one commit. Roll back with `git revert` + push (the pipeline redeploys the old code with full
  checks), or immediately with `scripts/deploy.sh <previous tag>`.
- **No secrets in Git.** The Jenkins API token is in a mode-600 file outside the repo; the job
  needs no Git credentials (public repo); Terraform state is outside the repo.
- **One real CI bug found.** The first build's Deploy failed because systemd services do not
  get `WSL_DISTRO_NAME`, which minikube uses on WSL2 to pick the API server address (details
  in the evidence). Fixed by setting it in the Jenkinsfile.

## Phase 7: Monitoring (Prometheus + Grafana)

`scripts/deploy.sh` deploys the API **and** the monitoring stack in one `terraform apply`
(module [infra/terraform/modules/monitoring](infra/terraform/modules/monitoring)). Everything
is code: scrape jobs, alert/recording rules
([rules/](infra/terraform/modules/monitoring/rules)), the Grafana datasource and the
dashboard ([dashboards/fraud-api.json](infra/terraform/modules/monitoring/dashboards/fraud-api.json)).

```bash
terraform -chdir=infra/terraform output prometheus_url grafana_url grafana_dashboard_url
# Prometheus http://192.168.58.2:30090   Grafana http://192.168.58.2:30030 (user admin)

python scripts/prom_query.py --url http://192.168.58.2:30090 targets      # all targets up?
python scripts/prom_query.py --url http://192.168.58.2:30090 alerts       # pending/firing alerts
python scripts/prom_query.py --url http://192.168.58.2:30090 query '<PromQL>'
scripts/monitoring_traffic.sh            # real test.csv traffic: steady, burst, invalid (4xx)
```

**From a Windows browser** (WSL2 in NAT mode cannot reach the Minikube IP), forward to localhost:
`kubectl -n monitoring port-forward --address 127.0.0.1 svc/grafana 3000:80` and
`kubectl -n monitoring port-forward --address 127.0.0.1 svc/prometheus-server 9090:80`, then
open http://localhost:3000 and http://localhost:9090.

**Grafana password.** A sensitive Terraform variable, `grafana_admin_password`, set through
`TF_VAR_grafana_admin_password`. `deploy.sh` reads it from
`~/.config/fraud-detection/grafana-admin-password` (mode 600, outside the repo; Jenkins runs
as the same user) when the variable is not exported. Terraform puts it in a Kubernetes
Secret that Grafana reads (`admin.existingSecret`), so it is not in the Helm values. Show it
with `cat ~/.config/fraud-detection/grafana-admin-password`.

| Component | Chart (pinned) | Requests | Limits | Used during a load burst (`kubectl top`) |
|---|---|---|---|---|
| prometheus-server | prometheus-community/prometheus 31.0.2 (Prometheus 3.16) | 128Mi | 384Mi | 64Mi |
| config reloader | (same) | 16Mi | 32Mi | 21Mi |
| kube-state-metrics | (subchart) | 48Mi | 96Mi | 36Mi |
| Grafana | grafana-community/grafana 14.9.0 (Grafana 13.4) | 192Mi | 512Mi | 292Mi |
| **Total** | | **~384Mi** | **~1 GiB** | **413Mi** |

Evidence: [docs/phase7-evidence.md](docs/phase7-evidence.md).

### Design choices (viva notes)

- **Plain `prometheus` + `grafana` charts, not kube-prometheus-stack.** kube-prometheus-stack
  also runs the Prometheus Operator, Alertmanager, node-exporter and Grafana sidecars, and ships
  dozens of default rules and dashboards that scrape far more series (all control-plane
  components). It was not installed here, so there is no measurement of it; the plain charts with
  Alertmanager, Pushgateway and node-exporter **disabled** do everything this project needs at
  ~1 GiB of limits, measured below the 1.5 GB budget.
- **Own namespace `monitoring`.** The stack has a different lifecycle and permissions than the
  app (Prometheus needs cluster-wide read access for service discovery); separating them keeps
  the app namespace app-only and lets either side be deleted or quota'd on its own.
- **Grafana from the `grafana-community` repo.** The Grafana Helm chart moved there; the old
  `grafana.github.io` repo stopped at 10.5.14 (January 2026).
- **Why pin chart versions.** A chart upgrade can change defaults (or the values format); pinning
  plus Terraform makes every `apply` install exactly the same thing.
- **Scrape jobs: labels vs annotations.** Prometheus discovers pods through the Kubernetes API
  (`kubernetes_sd_configs`, role `pod`) and keeps those whose **label**
  `app.kubernetes.io/name=fraud-api` matches. Labels identify objects and are what selectors
  use (the Deployment and Service select pods with the same label). **Annotations**
  (`prometheus.io/scrape`, `prometheus.io/port`, `prometheus.io/path`) are free-form metadata
  that nothing selects on; the job reads them to know how to scrape. New pods (rollout, HPA)
  are picked up within one scrape interval; deleted pods disappear.
- **Filtered metrics.** cAdvisor and kube-state-metrics are reduced (`metric_relabel_configs`,
  3 collectors, 2 namespaces) to the series the dashboard and alerts use: ~1,300 series in
  total (1,730 with 5 API pods), so Prometheus runs in < 100 MiB.
- **Retention 3 days** (`--storage.tsdb.retention.time=3d`, plus a 1 GB size cap) on a 2 Gi
  PersistentVolume, so data survives a Prometheus restart.
- **No Alertmanager.** Prometheus evaluates the rules itself; alerts show as pending/firing in
  its UI and API and as the `ALERTS` series in Grafana. Alertmanager would only add routing
  (email, Slack), which a laptop demo does not need.
- **No fake data.** Every panel and alert uses metrics scraped from the running API pods,
  cAdvisor or kube-state-metrics. The fraud-ratio baseline is not a constant either: the API
  exports `fraud_model_test_fraud_prediction_ratio`, computed at start-up from the
  `model_info.json` baked into the image ((tp+fp)/n on the offline test set = 0.31%).

### Alert rules

| Alert | Condition | Why this threshold |
|---|---|---|
| FraudApiNoReadyPods (critical) | ready replicas < 1, or no API target up, for 1 min | Total outage. min 3 replicas, so one pod restart never triggers it |
| FraudApiHighServerErrorRate (critical) | 5xx > 1% of /predict requests for 5 min (≥ 0.1 req/s) | 5xx are always our fault; the traffic floor stops one error in a quiet minute from paging |
| FraudApiHighClientErrorRate (warning) | 4xx > 5% for 10 min | Callers sending bad data (e.g. upstream schema change); a few 422s are normal |
| FraudApiHighLatencyP95 (warning) | /predict p95 > 100 ms for 5 min | Steady-state p95 is 29-41 ms; rollouts briefly reach 75-230 ms, which `for: 5m` ignores |
| FraudPredictionRatioDrift (warning) | fraud ratio over 1 h > 5x or < 1/5 of the test-set ratio, ≥ 2,000 predictions, for 15 min | At 0.31%, 2,000 predictions give ~6 flags: 0 or ≥ 32 is very unlikely by chance |

### PromQL examples

```promql
# Requests per second (excluding Prometheus' own /metrics scrapes)
sum by (endpoint) (rate(fraud_api_requests_total{job="fraud-api",endpoint!="/metrics"}[1m]))

# p95 latency of /predict, from the histogram buckets (linear interpolation inside a bucket)
histogram_quantile(0.95, sum by (le) (rate(fraud_api_request_duration_seconds_bucket{job="fraud-api",endpoint="/predict"}[5m])))

# Share of /predict requests that were 4xx
sum(rate(fraud_api_requests_total{job="fraud-api",endpoint=~"/predict.*",status=~"4.."}[5m]))
  / sum(rate(fraud_api_requests_total{job="fraud-api",endpoint=~"/predict.*"}[5m]))

# Live fraud-prediction ratio vs the model's own test-set ratio
fraud:fraud_prediction_ratio:5m
fraud:model_test_fraud_prediction_ratio

# Ready API pods and per-pod CPU (cores)
kube_deployment_status_replicas_ready{namespace="fraud-detection",deployment="fraud-api"}
sum by (pod) (rate(container_cpu_usage_seconds_total{namespace="fraud-detection",container="fraud-api"}[1m]))
```

`rate(counter[1m])` is the per-second increase over the last minute (counter resets from pod
restarts are handled); `increase()` is the same times the window; `histogram_quantile`
estimates a quantile from cumulative `_bucket` counters.

## Phase 8: Web UI

One page served by the API itself at `/` ([app/static/](app/static)): plain HTML, CSS and
JavaScript, no frameworks, nothing loaded from other origins. It is deployed with the API
(same image, same Terraform/Jenkins pipeline), at the Service URL:

```bash
terraform -chdir=infra/terraform output -raw service_url     # http://192.168.58.2:30080 -> open "/"
# From a Windows browser (WSL2 NAT): kubectl -n fraud-detection port-forward --address 127.0.0.1 svc/fraud-api 8090:80
#                                     then http://localhost:8090/
```

What it does:

- **Load random real transaction** picks a row from `app/static/sample_transactions.json` and
  fills the form; the row's position in `test.csv` and its **actual label** are shown.
  Editing a field marks the label as unknown (it no longer describes the transaction).
  Typing a transaction or pasting a JSON row also works (`isFraud` in pasted JSON is used as
  the actual label; unknown keys are reported, not sent).
- **Predict** calls `POST /predict` on the same origin and shows the predicted label, the fraud
  probability against the decision threshold, the actual label, whether the model was right,
  server and round-trip latency, and the model version (`GET /model`).
- **Session counters** (kept in `sessionStorage`): predictions made, correct (out of those
  with a known label), frauds caught (out of actual frauds), and the last 10 predictions.
- **422 errors** from the API's validation are listed per field and the fields are marked
  (e.g. a negative amount, a type other than TRANSFER/CASH_OUT, an empty field).
- Responsive (two columns, one on narrow screens); light and dark follow the OS setting.

**The sample is real held-out data.** `scripts/make_ui_sample.py` draws a reproducible random
sample from `data/test.csv` (the 20% test split never used for training): 300 legitimate and
100 fraudulent rows, `random_state=42`, each with its actual label (`isFraud`) and its row
position (`test_row`). Fraud is over-represented on purpose (0.3% in the test set) so both
classes appear in a demo. The file is **generated, not committed** (data stays out of Git,
like `model_artifacts/`): Jenkins generates it in the Export stage, `build_image.sh` refuses to
build without it, and the image's build-time smoke test checks it is inside the image.
`tests/test_ui.py` checks every sample row against `data/test.csv` (features and label), that
regenerating gives the same file, and that the API scores all 400 rows exactly like the model.

**Security.** `/` and `/static/*` are served with a strict Content-Security-Policy
(`default-src 'self'; script-src 'self'; ...`): no inline scripts, no third-party code, calls only
to this API. All values are written with `textContent`, never as HTML. (`/docs` keeps FastAPI's
default, since Swagger UI loads from a CDN.)

**Metrics.** Page and asset requests appear in Prometheus as `endpoint="/"` and
`endpoint="/static"`; the UI's predictions are ordinary `/predict` requests.

Evidence: [docs/phase8-evidence.md](docs/phase8-evidence.md).

### Phase 8 screenshots

<!-- Screenshots to be added. Put the images in docs/screenshots/ and replace each TODO. -->

| # | Screenshot | Shows |
|---|---|---|
| 1 | TODO `docs/screenshots/ui-fraud-caught.png` | A real fraud row loaded and predicted: Fraudulent, probability, actual label, "Model correct? Yes" |
| 2 | TODO `docs/screenshots/ui-legit.png` | A real legitimate row: Legitimate, low probability, correct |
| 3 | TODO `docs/screenshots/ui-422.png` | Validation error: e.g. a negative amount, listed per field with the field marked |
| 4 | TODO `docs/screenshots/ui-session.png` | Session counters and the last-predictions table after several predictions |
| 5 | TODO `docs/screenshots/ui-dark-mobile.png` | Dark mode and the one-column layout (narrow window) |
| 6 | TODO `docs/screenshots/jenkins-stages-build8.png` | Jenkins build #8 stage view: all stages green |

