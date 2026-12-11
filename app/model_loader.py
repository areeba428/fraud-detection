"""Load the exported model folder (see scripts/export_model.py)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import mlflow.sklearn

from fraud_detection.features import FEATURE_COLUMNS

INFO_FILE = "model_info.json"


class ModelLoadError(RuntimeError):
    pass


@dataclass
class LoadedModel:
    model: object
    version: str
    info: dict


def load_model(model_path: Path, n_jobs: int = 1) -> LoadedModel:
    if not (model_path / "MLmodel").is_file():
        raise ModelLoadError(
            f"No MLflow model found at MODEL_PATH={model_path}. "
            "Run `python scripts/export_model.py` first, or set MODEL_PATH to an exported model folder."
        )
    info_file = model_path / INFO_FILE
    if not info_file.is_file():
        raise ModelLoadError(f"{info_file} is missing; re-run scripts/export_model.py")
    info = json.loads(info_file.read_text())

    model = mlflow.sklearn.load_model(str(model_path))
    names = list(getattr(model, "feature_names_in_", []))
    if names != FEATURE_COLUMNS:
        raise ModelLoadError(f"Model expects features {names}, but feature module produces {FEATURE_COLUMNS}")
    model.n_jobs = n_jobs
    return LoadedModel(model=model, version=str(info["version"]), info=info)
