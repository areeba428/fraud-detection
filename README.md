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
