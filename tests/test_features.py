import pandas as pd
import pytest

from fraud_detection.features import FEATURE_COLUMNS, build_features

ROW = {
    "step": 409, "type": "TRANSFER", "amount": 100.0,
    "oldbalanceOrg": 250.0, "newbalanceOrig": 150.0,
    "oldbalanceDest": 40.0, "newbalanceDest": 140.0,
}


def test_single_row_has_all_columns_in_order():
    X = build_features(pd.DataFrame([ROW]))
    assert list(X.columns) == FEATURE_COLUMNS
    assert (X.dtypes == "float32").all()


def test_values_are_computed_correctly():
    x = build_features(pd.DataFrame([ROW])).iloc[0]
    assert x["type_TRANSFER"] == 1 and x["type_CASH_OUT"] == 0
    assert x["hour"] == 409 % 24
    assert x["errorBalanceOrig"] == 150 + 100 - 250  # 0: books balance
    assert x["errorBalanceDest"] == 40 + 100 - 140   # 0: books balance


def test_cash_out_one_hot():
    x = build_features(pd.DataFrame([{**ROW, "type": "CASH_OUT"}])).iloc[0]
    assert x["type_CASH_OUT"] == 1 and x["type_TRANSFER"] == 0


def test_rejects_unsupported_type():
    with pytest.raises(ValueError, match="Unsupported transaction type"):
        build_features(pd.DataFrame([{**ROW, "type": "PAYMENT"}]))


def test_rejects_missing_column():
    with pytest.raises(ValueError, match="Missing required columns"):
        build_features(pd.DataFrame([{k: v for k, v in ROW.items() if k != "amount"}]))


def test_json_float64_input_matches_training_float32_input():
    """Regression test for training/serving skew: training loads money columns as
    float32, the API receives float64 JSON. Both must give identical features."""
    row = {"step": 228, "type": "CASH_OUT", "amount": 119924.13, "oldbalanceOrg": 119925.0,
           "newbalanceOrig": 0.87, "oldbalanceDest": 269707.09, "newbalanceDest": 389631.19}
    api_like = pd.DataFrame([row])  # float64, as parsed from JSON
    training_like = api_like.astype({c: "float32" for c in row if c not in ("step", "type")})
    pd.testing.assert_frame_equal(build_features(api_like), build_features(training_like))
