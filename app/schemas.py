"""Request/response schemas. Field names match the raw PaySim columns, so rows
from data/test.csv (minus isFraud) can be sent unchanged."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Label = Literal["Fraudulent", "Legitimate"]

# A real fraudulent transaction from data/test.csv (Swagger example).
EXAMPLE_TRANSACTION = {
    "step": 409,
    "type": "TRANSFER",
    "amount": 175972.28,
    "oldbalanceOrg": 175972.28,
    "newbalanceOrig": 0.0,
    "oldbalanceDest": 0.0,
    "newbalanceDest": 0.0,
}


def _money() -> float:
    return Field(ge=0, allow_inf_nan=False)


class Transaction(BaseModel):
    # extra="forbid": a misspelled field (e.g. "oldbalanceOrig") is a 422, not silently ignored.
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [EXAMPLE_TRANSACTION]})

    step: int = Field(ge=1, description="Simulation hour (1 step = 1 hour)")
    type: Literal["TRANSFER", "CASH_OUT"]
    amount: float = _money()
    oldbalanceOrg: float = _money()
    newbalanceOrig: float = _money()
    oldbalanceDest: float = _money()
    newbalanceDest: float = _money()


class PredictionResponse(BaseModel):
    prediction: Label
    fraud_probability: float
    model_version: str
    latency_ms: float


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The 1000 limit is enforced in the endpoint from MAX_BATCH_SIZE (env var).
    transactions: list[Transaction] = Field(min_length=1)


class BatchItem(BaseModel):
    prediction: Label
    fraud_probability: float


class BatchResponse(BaseModel):
    predictions: list[BatchItem]
    count: int
    fraud_count: int
    model_version: str
    latency_ms: float
