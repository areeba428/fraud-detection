"""Metric computation and plots used for test-set evaluation."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless backend: no display in WSL/containers/CI
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import (
    ConfusionMatrixDisplay,
    PrecisionRecallDisplay,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def compute_metrics(y_true, y_proba, threshold: float = 0.5) -> tuple[dict, np.ndarray]:
    """Threshold-dependent (precision/recall/F1) and ranking (PR-AUC/ROC-AUC) metrics."""
    y_pred = (y_proba >= threshold).astype(int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = cm.ravel()
    metrics = {
        "test_precision": precision_score(y_true, y_pred, zero_division=0),
        "test_recall": recall_score(y_true, y_pred),
        "test_f1": f1_score(y_true, y_pred),
        # Average precision is sklearn's standard estimator of the area under the PR curve.
        "test_pr_auc": average_precision_score(y_true, y_proba),
        "test_roc_auc": roc_auc_score(y_true, y_proba),
        "test_tn": int(tn), "test_fp": int(fp), "test_fn": int(fn), "test_tp": int(tp),
    }
    return metrics, cm


def plot_confusion_matrix(cm: np.ndarray, title: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(5, 4.5))
    ConfusionMatrixDisplay(cm, display_labels=["legit", "fraud"]).plot(
        ax=ax, cmap="Blues", values_format=",d", colorbar=False
    )
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def plot_pr_curve(y_true, y_proba, title: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(5, 4.5))
    PrecisionRecallDisplay.from_predictions(y_true, y_proba, ax=ax, plot_chance_level=True)
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path


def feature_importance_table(feature_names, importances) -> pd.DataFrame:
    return (
        pd.DataFrame({"feature": feature_names, "importance": importances})
        .sort_values("importance", ascending=False)
        .reset_index(drop=True)
    )


def plot_feature_importances(table: pd.DataFrame, title: str, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(6, 4.5))
    t = table.iloc[::-1]
    ax.barh(t["feature"], t["importance"], color="#2b6cb0")
    ax.set_xlabel("Mean decrease in impurity")
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path
