# CLAUDE.md: Real-Time Fraud Detection System (MLOps university project)

RandomForest fraud detector trained on PaySim, tracked in MLflow, served by FastAPI in
Docker, deployed to Minikube by Terraform, built and deployed by Jenkins. See README.md
for full documentation and docs/phase*-evidence.md for recorded proof of each phase.

## Rules (instructor requirements)

- No fake or dummy results: real training, real metrics, the real model in every test
  and deployment. No mocked models, no hardcoded predictions.
- Deployment is fully automated with Terraform (`infra/terraform`, via `scripts/deploy.sh`).
  `k8s/` is the superseded Phase 4 YAML, kept as a reference only.
- Never commit data, models, state or secrets: `data/`, `mlartifacts/`, `mlflow.db`,
  `model_artifacts/`, `*.tfstate*` and `terraform.tfvars` are gitignored.

## Environment conventions

- WSL2 Ubuntu laptop with ~7.7 GB RAM usable by WSL. Python 3.12.3 venv at `.venv`; never
  install packages globally. Pin every new package in `requirements.txt` (and in
  `requirements-api.txt` if the container needs it).
- **Minikube: always pass `-p fraud-detection`.** The default `minikube` profile is a
  different cluster (kubeflow, mlops). Never start, stop or delete it from this project.
  The kubectl context is `fraud-detection`.
- On WSL2, Minikube cannot set the CPU cap itself. After creating the profile, run
  `docker update --cpus=4 fraud-detection`.
- MLflow server: http://127.0.0.1:5000 (SQLite `mlflow.db`, artifacts in `./mlartifacts`
  as absolute local paths). Do not start a second server.
- Host port 8000 belongs to another project (myopia-screening). The API uses host port 8001
  (Docker) and NodePort 30080 (Kubernetes).
- Terraform state: `~/.local/state/fraud-detection/terraform.tfstate`, shared by every
  checkout on this machine (your terminal and the Jenkins workspace).
- Monitoring: namespace `monitoring`, Prometheus NodePort 30090, Grafana NodePort 30030 (user admin,
  password in `~/.config/fraud-detection/grafana-admin-password`, mode 600, read by deploy.sh).
  Keep the stack within ~1.5 GB (now ~384Mi requests / ~1 GiB limits).
- Jenkins: native systemd service at http://localhost:8080, running as user `reeba`
  (systemd override, 1 GB heap). Other Jenkins jobs exist and must not be touched.
- Do not use sudo in automation. Ask the user to run sudo commands.

## Key commands

```bash
source .venv/bin/activate
ruff check .                                      # lint
pytest -v                                         # real model + real test rows
scripts/build_image.sh                            # -> fraud-api:v<model_version>-<git sha>
scripts/deploy.sh <tag>                           # build if missing -> image load -> terraform apply
scripts/k8s_verify.sh [--quick]                   # cluster checks (+ full test set)
python scripts/evaluate_api.py --url http://$(minikube -p fraud-detection ip):30080 \
    --check-against model_artifacts/model_info.json --reference CLAUDE.md
scripts/jenkins_job.sh                            # create/update the Jenkins job from ci/jenkins/
python scripts/prom_query.py --url http://$(minikube -p fraud-detection ip):30090 targets   # or query/alerts/dashboard
scripts/monitoring_traffic.sh                     # real traffic: steady, burst, invalid (4xx)
scripts/alert_test.sh                             # API down ~1.5 min: FraudApiNoReadyPods fires, clears
```

## Reference metrics

Offline test-set results of `fraud-detector` v1 (@champion, run `rf_class_weight_balanced`)
on `data/test.csv` (554,082 transactions, 1,643 fraud) at threshold 0.5. Every deployment
must reproduce them exactly. CI fails otherwise (`evaluate_api.py --reference CLAUDE.md`).

<!-- reference-metrics: parsed by scripts/evaluate_api.py; keep the key=value format -->
```text
test_precision=0.9490
test_recall=0.9976
test_tp=1639
test_fp=88
test_fn=4
test_tn=552351
```

## Progress

| Phase | Status | Evidence |
|---|---|---|
| 1. Training + MLflow tracking | done | README Phase 1; MLflow experiment `fraud-detection` |
| 2. FastAPI service | done | `tests/`, README Phase 2 |
| 3. Docker image | done | README Phase 3 measurements |
| 4. Kubernetes manifests (Minikube) | done (superseded by Terraform) | docs/phase4-evidence.md |
| 5. Terraform (kubernetes + helm providers) | done | docs/phase5-evidence.md |
| 6. Jenkins CI/CD (pollSCM, 9 stages, metric gate) | done | docs/phase6-evidence.md |
| 7. Prometheus + Grafana (Terraform module, alerts, provisioned dashboard) | done | docs/phase7-evidence.md |
| 8. Minimal HTML frontend | not started | |
