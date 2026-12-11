"""Export models:/fraud-detector@champion from the MLflow registry into a
self-contained local folder (default ./model_artifacts), plus model_info.json.

The API loads from this folder, so it does not need the MLflow server at
runtime, and the Docker image (Phase 3) can bake the folder in.

Usage:  python scripts/export_model.py [--dest model_artifacts]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import mlflow
from mlflow.tracking import MlflowClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fraud_detection import config  # noqa: E402

INFO_FILE = "model_info.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=str(ROOT / "model_artifacts"))
    args = ap.parse_args()
    dest = Path(args.dest)

    mlflow.set_tracking_uri(config.MLFLOW_TRACKING_URI)
    client = MlflowClient()
    name, alias = config.REGISTERED_MODEL_NAME, config.MODEL_ALIAS
    mv = client.get_model_version_by_alias(name, alias)
    uri = f"models:/{name}@{alias}"
    print(f"Exporting {uri} (version {mv.version}, run {mv.run_id}) -> {dest}")

    # Download to a temp dir first, then swap: a failed download never leaves a
    # half-written model folder behind.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        local = Path(mlflow.artifacts.download_artifacts(artifact_uri=uri, dst_path=tmp))
        run = client.get_run(mv.run_id)
        info = {
            "name": name,
            "version": str(mv.version),
            "alias": alias,
            "run_id": mv.run_id,
            "run_name": run.info.run_name,
            "source": mv.source,
            "test_metrics": {k: v for k, v in run.data.metrics.items() if k.startswith("test_")},
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        (local / INFO_FILE).write_text(json.dumps(info, indent=2))
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(local), dest)

    files = sorted(p.name for p in dest.iterdir())
    size_mb = sum(p.stat().st_size for p in dest.iterdir()) / 1e6
    print(f"Done: {len(files)} files, {size_mb:.1f} MB: {files}")


if __name__ == "__main__":
    main()
