"""Central configuration. Every value can be overridden with an environment
variable, so the same code works locally, in Docker and in Kubernetes."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", PROJECT_ROOT / "data"))
RAW_DATA_PATH = DATA_DIR / "paysim_dataset.csv"
TRAIN_PATH = DATA_DIR / "train.parquet"  # parquet: ~10x smaller and faster than CSV
TEST_PATH = DATA_DIR / "test.csv"        # CSV as required: easy for demos/load tests

MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
EXPERIMENT_NAME = os.getenv("MLFLOW_EXPERIMENT_NAME", "fraud-detection")
REGISTERED_MODEL_NAME = os.getenv("REGISTERED_MODEL_NAME", "fraud-detector")
MODEL_ALIAS = "champion"  # the API will load models:/fraud-detector@champion

RANDOM_STATE = 42
TEST_SIZE = 0.20
TUNING_SUBSAMPLE_SIZE = 500_000
N_ITER = int(os.getenv("N_ITER", "15"))
CV_FOLDS = 3
DECISION_THRESHOLD = 0.5
