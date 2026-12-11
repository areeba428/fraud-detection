"""Feature engineering shared by training and the inference API.

Works on any DataFrame that has the raw transaction columns, from the full
2.7M-row training set down to a single API request.
"""
from __future__ import annotations

import pandas as pd

KEPT_TYPES = ("TRANSFER", "CASH_OUT")  # the only types where PaySim fraud occurs
TARGET = "isFraud"

# Raw columns needed for features. nameOrig, nameDest and isFlaggedFraud are
# deliberately excluded (IDs are high-cardinality noise; isFlaggedFraud is the
# output of a legacy rule, not an input a new model should rely on).
RAW_FEATURE_COLUMNS = [
    "step", "type", "amount",
    "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest",
]

RAW_DTYPES = {
    "step": "int16",
    "type": "category",
    "amount": "float32",
    "oldbalanceOrg": "float32",
    "newbalanceOrig": "float32",
    "oldbalanceDest": "float32",
    "newbalanceDest": "float32",
    TARGET: "int8",
}

# Fixed order: the model is trained on exactly these columns in this order.
FEATURE_COLUMNS = [
    "type_CASH_OUT", "type_TRANSFER",
    "amount",
    "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest",
    "hour",
    "errorBalanceOrig", "errorBalanceDest",
]


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Return the model feature matrix (float32, FEATURE_COLUMNS order).

    One-hot encoding is written out explicitly instead of pd.get_dummies,
    because get_dummies on a single API request would only produce the column
    for that request's type.
    """
    missing = [c for c in RAW_FEATURE_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    tx_type = df["type"].astype(str)
    unknown = sorted(set(tx_type.unique()) - set(KEPT_TYPES))
    if unknown:
        raise ValueError(f"Unsupported transaction type(s) {unknown}; expected one of {KEPT_TYPES}")

    # Round raw money columns to float32 FIRST, exactly as training loaded them
    # (RAW_DTYPES), then do the arithmetic in float64. Without the float32 step,
    # JSON float64 inputs give slightly different errorBalance* values than
    # training saw (training/serving skew: up to 0.44 probability difference).
    def money(col: str) -> pd.Series:
        return df[col].astype("float32").astype("float64")

    amount = money("amount")
    old_org = money("oldbalanceOrg")
    new_org = money("newbalanceOrig")
    old_dest = money("oldbalanceDest")
    new_dest = money("newbalanceDest")

    out = pd.DataFrame(
        {
            "type_CASH_OUT": (tx_type == "CASH_OUT").astype("float32"),
            "type_TRANSFER": (tx_type == "TRANSFER").astype("float32"),
            "amount": amount,
            "oldbalanceOrg": old_org,
            "newbalanceOrig": new_org,
            "oldbalanceDest": old_dest,
            "newbalanceDest": new_dest,
            "hour": df["step"].astype("int64") % 24,  # step = 1 simulated hour
            "errorBalanceOrig": new_org + amount - old_org,
            "errorBalanceDest": old_dest + amount - new_dest,
        },
        index=df.index,
    )
    # sklearn trees work in float32 internally anyway.
    return out[FEATURE_COLUMNS].astype("float32")
