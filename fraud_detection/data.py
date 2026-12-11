"""Load PaySim memory-efficiently, filter, and create the stratified split.

Run:  python -m fraud_detection.data
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
from sklearn.model_selection import train_test_split

from fraud_detection import config
from fraud_detection.features import KEPT_TYPES, RAW_DTYPES, RAW_FEATURE_COLUMNS, TARGET


def load_filtered(path: Path = config.RAW_DATA_PATH) -> pd.DataFrame:
    """Read only the needed columns with compact dtypes, keep TRANSFER/CASH_OUT."""
    df = pd.read_csv(path, usecols=RAW_FEATURE_COLUMNS + [TARGET], dtype=RAW_DTYPES)
    df = df[df["type"].isin(KEPT_TYPES)].reset_index(drop=True)
    df["type"] = df["type"].cat.remove_unused_categories()
    return df


def split_and_save(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stratified 80/20 split; the test set keeps the original fraud ratio."""
    train_df, test_df = train_test_split(
        df, test_size=config.TEST_SIZE, stratify=df[TARGET], random_state=config.RANDOM_STATE
    )
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    train_df.reset_index(drop=True).to_parquet(config.TRAIN_PATH, index=False)
    test_df.reset_index(drop=True).to_csv(config.TEST_PATH, index=False, float_format="%.2f")
    return train_df, test_df


def load_train() -> pd.DataFrame:
    return pd.read_parquet(config.TRAIN_PATH)


def load_test() -> pd.DataFrame:
    return pd.read_csv(config.TEST_PATH, dtype=RAW_DTYPES)


def main() -> None:
    t0 = time.perf_counter()
    df = load_filtered()
    print(f"Loaded + filtered {len(df):,} rows in {time.perf_counter() - t0:.1f}s "
          f"({df.memory_usage(deep=True).sum() / 1e6:.0f} MB in memory)")
    print(df["type"].value_counts().to_string())
    train_df, test_df = split_and_save(df)
    for name, part in (("train", train_df), ("test", test_df)):
        print(f"{name}: {len(part):,} rows, {int(part[TARGET].sum()):,} fraud "
              f"({part[TARGET].mean():.4%})")
    print(f"Saved {config.TRAIN_PATH} and {config.TEST_PATH}")


if __name__ == "__main__":
    main()
