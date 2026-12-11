"""Phase 1 training: tune on a subsample, train on the full training set,
evaluate on the untouched test set, log everything to MLflow, and register
the best model as "fraud-detector".

Run:  python -m fraud_detection.train
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline as ImbPipeline
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import RandomizedSearchCV, StratifiedKFold

from fraud_detection import config
from fraud_detection.data import load_test, load_train
from fraud_detection.evaluate import (
    compute_metrics,
    feature_importance_table,
    plot_confusion_matrix,
    plot_feature_importances,
    plot_pr_curve,
)
from fraud_detection.features import FEATURE_COLUMNS, TARGET, build_features

RF_SEARCH_SPACE = {
    "n_estimators": [100, 200, 300],
    "max_depth": [None, 10, 20, 30],
    "min_samples_split": [2, 5, 10],
    "min_samples_leaf": [1, 2, 4],
    "max_features": ["sqrt", 0.5, 0.8],
}


def tuning_subsample(X: pd.DataFrame, y: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """All fraud rows + random non-fraud rows, ~TUNING_SUBSAMPLE_SIZE total (training set only)."""
    rng = np.random.default_rng(config.RANDOM_STATE)
    fraud_idx = np.flatnonzero(y.to_numpy() == 1)
    legit_idx = np.flatnonzero(y.to_numpy() == 0)
    n_legit = min(len(legit_idx), config.TUNING_SUBSAMPLE_SIZE - len(fraud_idx))
    idx = np.sort(np.concatenate([fraud_idx, rng.choice(legit_idx, n_legit, replace=False)]))
    return X.iloc[idx], y.iloc[idx]


def build_candidates() -> dict[str, tuple[object, dict]]:
    """Run name -> (estimator, search space)."""
    rf_balanced = RandomForestClassifier(
        class_weight="balanced", n_jobs=-1, random_state=config.RANDOM_STATE
    )
    smote_pipe = ImbPipeline(
        [
            # Inside the pipeline, SMOTE runs only on the training folds during CV,
            # never on validation folds and never on the test set.
            ("smote", SMOTE(random_state=config.RANDOM_STATE)),
            ("rf", RandomForestClassifier(n_jobs=-1, random_state=config.RANDOM_STATE)),
        ]
    )
    smote_space = {f"rf__{k}": v for k, v in RF_SEARCH_SPACE.items()}
    smote_space.update(
        {
            # minority/majority ratio after resampling (1.0 = fully balanced)
            "smote__sampling_strategy": [0.1, 0.25, 0.5, 1.0],
            "smote__k_neighbors": [3, 5, 7],
        }
    )
    return {
        "rf_class_weight_balanced": (rf_balanced, RF_SEARCH_SPACE),
        "rf_smote": (smote_pipe, smote_space),
    }


def run_experiment(name, estimator, space, X_sub, y_sub, X_train, y_train, X_test, y_test) -> dict:
    with mlflow.start_run(run_name=name) as run, tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        mlflow.set_tags({"phase": "1-training", "imbalance_strategy": name})
        mlflow.log_params(
            {
                "model_type": "RandomForestClassifier",
                "imbalance_strategy": "class_weight=balanced" if "balanced" in name else "SMOTE",
                "random_state": config.RANDOM_STATE,
                "search_n_iter": config.N_ITER,
                "search_cv_folds": config.CV_FOLDS,
                "search_scoring": "average_precision (PR-AUC)",
                "tuning_rows": len(X_sub),
                "tuning_fraud_rows": int(y_sub.sum()),
                "train_rows": len(X_train),
                "train_fraud_rows": int(y_train.sum()),
                "test_rows": len(X_test),
                "test_fraud_rows": int(y_test.sum()),
                "features": ",".join(FEATURE_COLUMNS),
                "decision_threshold": config.DECISION_THRESHOLD,
            }
        )

        # 1) Hyperparameter search on the training subsample.
        # n_jobs=1 here, n_jobs=-1 inside the forest: parallel CV would copy the
        # data per worker and can exhaust WSL's RAM; forest threads share memory.
        search = RandomizedSearchCV(
            estimator,
            space,
            n_iter=config.N_ITER,
            scoring="average_precision",
            cv=StratifiedKFold(config.CV_FOLDS, shuffle=True, random_state=config.RANDOM_STATE),
            refit=False,  # we refit ourselves on the FULL training set below
            n_jobs=1,
            random_state=config.RANDOM_STATE,
            verbose=1,
            error_score="raise",
        )
        t0 = time.perf_counter()
        search.fit(X_sub, y_sub)
        tuning_time = time.perf_counter() - t0
        best = search.best_params_
        print(f"[{name}] best CV PR-AUC={search.best_score_:.4f} params={best} ({tuning_time:.0f}s)")
        mlflow.log_params({f"best_{k.split('__')[-1]}": v for k, v in best.items()})
        mlflow.log_metrics(
            {
                "cv_best_pr_auc": search.best_score_,
                "cv_best_pr_auc_std": float(
                    search.cv_results_["std_test_score"][search.best_index_]
                ),
                "tuning_time_sec": tuning_time,
            }
        )
        cv_path = tmp / "cv_results.csv"
        pd.DataFrame(search.cv_results_).sort_values("rank_test_score").to_csv(cv_path, index=False)
        mlflow.log_artifact(str(cv_path), "tuning")

        # 2) Final model on the full training set.
        final = clone(estimator).set_params(**best)
        t0 = time.perf_counter()
        final.fit(X_train, y_train)
        train_time = time.perf_counter() - t0
        # SMOTE is a training-time step only; the deployable model is the forest.
        rf = final.named_steps["rf"] if hasattr(final, "named_steps") else final
        print(f"[{name}] final fit on {len(X_train):,} rows took {train_time:.0f}s")

        # 3) Evaluate on the untouched test set.
        t0 = time.perf_counter()
        proba = rf.predict_proba(X_test)[:, 1]
        predict_time = time.perf_counter() - t0
        metrics, cm = compute_metrics(y_test, proba, config.DECISION_THRESHOLD)
        metrics.update(
            {
                "train_time_sec": train_time,
                "test_predict_time_sec": predict_time,
                "test_predict_ms_per_1k_rows": predict_time / len(X_test) * 1e6,
            }
        )
        mlflow.log_metrics(metrics)

        mlflow.log_artifact(
            str(plot_confusion_matrix(cm, f"{name} (test, t=0.5)", tmp / "confusion_matrix.png")),
            "plots",
        )
        mlflow.log_artifact(
            str(plot_pr_curve(y_test, proba, f"{name} (test)", tmp / "pr_curve.png")), "plots"
        )
        fi = feature_importance_table(FEATURE_COLUMNS, rf.feature_importances_)
        fi.to_csv(tmp / "feature_importances.csv", index=False)
        mlflow.log_artifact(str(tmp / "feature_importances.csv"), "feature_importance")
        mlflow.log_artifact(
            str(plot_feature_importances(fi, f"{name}", tmp / "feature_importances.png")),
            "feature_importance",
        )
        mlflow.log_dict({"features": FEATURE_COLUMNS}, "feature_columns.json")

        sample = X_test.head(5)
        model_info = mlflow.sklearn.log_model(
            rf,
            name="model",
            signature=infer_signature(sample, rf.predict(sample)),
            input_example=sample,
            # MLflow 3 saves sklearn models with skops (safer than pickle). The
            # tree node storage must be explicitly trusted; we built this model.
            skops_trusted_types=["sklearn.tree._tree.Tree"],
        )
        print(f"[{name}] test metrics: " + json.dumps(
            {k: round(v, 4) if isinstance(v, float) else v for k, v in metrics.items()}
        ))
        return {
            "name": name,
            "run_id": run.info.run_id,
            "model_uri": model_info.model_uri,
            "cv_best_pr_auc": search.best_score_,
            **metrics,
        }


def register_best(results: list[dict]) -> None:
    # Select on CV PR-AUC (training data only), NOT test metrics: choosing on the
    # test set would make its scores an optimistic, leaked estimate.
    best = max(results, key=lambda r: r["cv_best_pr_auc"])
    mv = mlflow.register_model(best["model_uri"], config.REGISTERED_MODEL_NAME)
    client = MlflowClient()
    client.set_registered_model_alias(config.REGISTERED_MODEL_NAME, config.MODEL_ALIAS, mv.version)
    client.update_model_version(
        config.REGISTERED_MODEL_NAME,
        mv.version,
        description=(
            f"RandomForest ({best['name']}), selected by CV PR-AUC={best['cv_best_pr_auc']:.4f}. "
            f"Test PR-AUC={best['test_pr_auc']:.4f}, recall={best['test_recall']:.4f}, "
            f"precision={best['test_precision']:.4f}. Input: fraud_detection.features.build_features."
        ),
    )
    client.set_model_version_tag(config.REGISTERED_MODEL_NAME, mv.version, "run_name", best["name"])
    print(f"Registered {config.REGISTERED_MODEL_NAME} v{mv.version} "
          f"(alias @{config.MODEL_ALIAS}) from run {best['name']}")


def load_previous_result(name: str) -> dict:
    """Fetch the latest FINISHED run with this name (and its logged model) from MLflow,
    so an interrupted job can resume without retraining runs that already completed."""
    exp = mlflow.get_experiment_by_name(config.EXPERIMENT_NAME)
    runs = mlflow.search_runs(
        [exp.experiment_id],
        filter_string=f"attributes.run_name = '{name}' and attributes.status = 'FINISHED'",
        order_by=["attributes.start_time DESC"],
        max_results=1,
        output_format="list",
    )
    if not runs:
        raise RuntimeError(f"No finished MLflow run named {name!r}; run it with --runs {name}")
    run = runs[0]
    models = mlflow.search_logged_models(
        experiment_ids=[exp.experiment_id],
        filter_string=f"source_run_id = '{run.info.run_id}'",
        output_format="list",
    )
    if not models:
        raise RuntimeError(f"Run {name!r} ({run.info.run_id}) has no logged model")
    print(f"[{name}] reusing finished run {run.info.run_id} from MLflow")
    return {
        "name": name,
        "run_id": run.info.run_id,
        "model_uri": f"models:/{models[0].model_id}",
        **run.data.metrics,
    }


def main() -> None:
    candidates = build_candidates()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", nargs="+", choices=list(candidates), default=list(candidates),
        help="Which experiments to train now; the others are reused from their latest "
             "finished MLflow run (default: train all).",
    )
    args = parser.parse_args()

    mlflow.set_tracking_uri(config.MLFLOW_TRACKING_URI)
    mlflow.set_experiment(config.EXPERIMENT_NAME)

    train_df, test_df = load_train(), load_test()
    X_train, y_train = build_features(train_df), train_df[TARGET].astype("int8")
    X_test, y_test = build_features(test_df), test_df[TARGET].astype("int8")
    del train_df, test_df
    X_sub, y_sub = tuning_subsample(X_train, y_train)
    print(f"train={len(X_train):,} test={len(X_test):,} tuning subsample={len(X_sub):,} "
          f"({int(y_sub.sum()):,} fraud)")

    results = [
        run_experiment(name, est, space, X_sub, y_sub, X_train, y_train, X_test, y_test)
        if name in args.runs
        else load_previous_result(name)
        for name, (est, space) in candidates.items()
    ]
    summary_cols = ["name", "cv_best_pr_auc", "test_precision", "test_recall", "test_f1",
                    "test_pr_auc", "test_roc_auc", "test_fp", "test_fn", "train_time_sec"]
    print(pd.DataFrame(results)[summary_cols].set_index("name").T.to_string())
    register_best(results)


if __name__ == "__main__":
    main()
