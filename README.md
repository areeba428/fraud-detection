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
