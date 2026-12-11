"""All runtime configuration comes from environment variables, so the same
image can be configured per environment by Kubernetes (ConfigMap/env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    model_path: Path
    decision_threshold: float
    max_batch_size: int
    model_n_jobs: int
    log_level: str


def get_settings() -> Settings:
    return Settings(
        model_path=Path(os.getenv("MODEL_PATH", PROJECT_ROOT / "model_artifacts")),
        decision_threshold=float(os.getenv("DECISION_THRESHOLD", "0.5")),
        max_batch_size=int(os.getenv("MAX_BATCH_SIZE", "1000")),
        # 1 thread per request: with -1, each single-row request would spin up a
        # thread pool (slower); in Kubernetes we scale out with more pods instead.
        model_n_jobs=int(os.getenv("MODEL_N_JOBS", "1")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
