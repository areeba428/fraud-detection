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
state is enough. In Phase 6, Jenkins runs on the same machine and uses the same state file.
