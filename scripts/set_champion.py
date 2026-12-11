"""Point the "champion" alias at the best version of the registered model.

"Best" = highest cross-validation PR-AUC of the run that produced the version
(the same rule train.py uses; test metrics are not used for selection).

Usage:  python scripts/set_champion.py            # pick best automatically
        python scripts/set_champion.py --version 3
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import mlflow
from mlflow.tracking import MlflowClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fraud_detection import config  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", help="set this version explicitly")
    args = ap.parse_args()

    mlflow.set_tracking_uri(config.MLFLOW_TRACKING_URI)
    client = MlflowClient()
    name = config.REGISTERED_MODEL_NAME
    versions = client.search_model_versions(f"name = '{name}'")
    if not versions:
        sys.exit(f"No versions of registered model '{name}' (run python -m fraud_detection.train)")

    print(f"Versions of '{name}':")
    scored = []
    for v in sorted(versions, key=lambda v: int(v.version)):
        m = client.get_run(v.run_id).data.metrics
        cv, test = m.get("cv_best_pr_auc", float("nan")), m.get("test_pr_auc", float("nan"))
        scored.append((cv, v))
        print(f"  v{v.version}: run={client.get_run(v.run_id).info.run_name} "
              f"cv_pr_auc={cv:.4f} test_pr_auc={test:.4f}")

    chosen = args.version or max(scored, key=lambda t: t[0])[1].version
    client.set_registered_model_alias(name, config.MODEL_ALIAS, chosen)
    print(f"Alias @{config.MODEL_ALIAS} -> {name} v{chosen}")


if __name__ == "__main__":
    main()
