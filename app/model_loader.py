"""Load the exported MLflow model folder (see scripts/export_model.py).

The folder is a standard MLflow model (MLmodel + model.skops). We read it the
same way mlflow.sklearn.load_model does (skops.io.load on the file named in the
MLmodel sklearn flavor) but without importing MLflow, which keeps the Docker
image small: MLflow and its dependencies are not needed to serve predictions.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import sklearn
import skops.io
import yaml

from fraud_detection.features import FEATURE_COLUMNS

INFO_FILE = "model_info.json"

# Our own allow-list. MLflow trusts whatever the MLmodel file lists, i.e. the
# model vouches for itself; we only accept types we have reviewed. A RandomForest
# needs exactly this one (tree node storage).
ALLOWED_TRUSTED_TYPES = ["sklearn.tree._tree.Tree"]


class ModelLoadError(RuntimeError):
    pass


@dataclass
class LoadedModel:
    model: object
    version: str
    info: dict


def _sklearn_flavor(model_path: Path) -> dict:
    mlmodel = yaml.safe_load((model_path / "MLmodel").read_text())
    flavor = mlmodel.get("flavors", {}).get("sklearn")
    if not flavor:
        raise ModelLoadError(f"{model_path}/MLmodel has no sklearn flavor")
    if flavor.get("serialization_format") != "skops":
        raise ModelLoadError(
            f"Only skops-serialized models are supported, got {flavor.get('serialization_format')!r}"
        )
    requested = set(flavor.get("skops_trusted_types") or [])
    if not requested <= set(ALLOWED_TRUSTED_TYPES):
        raise ModelLoadError(f"Model requests untrusted types {sorted(requested - set(ALLOWED_TRUSTED_TYPES))}")
    if flavor.get("sklearn_version") != sklearn.__version__:
        raise ModelLoadError(
            f"Model was saved with scikit-learn {flavor.get('sklearn_version')}, "
            f"but {sklearn.__version__} is installed; pin the same version"
        )
    return flavor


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

    flavor = _sklearn_flavor(model_path)
    model = skops.io.load(model_path / flavor["pickled_model"], trusted=ALLOWED_TRUSTED_TYPES)

    names = list(getattr(model, "feature_names_in_", []))
    if names != FEATURE_COLUMNS:
        raise ModelLoadError(f"Model expects features {names}, but feature module produces {FEATURE_COLUMNS}")
    model.n_jobs = n_jobs
    return LoadedModel(model=model, version=str(info["version"]), info=info)
