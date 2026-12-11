"""Private scoring endpoint called by the application backend."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from anomaly_model import MIN_FL_LOC, load_artifact, score_order

DEFAULT_MODEL_PATH = Path(__file__).with_name("anomaly_model.joblib")
MAX_EXACT_INTEGER = 2**53 - 1
NonemptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OrderCount = Annotated[int, Field(strict=True, ge=0, le=MAX_EXACT_INTEGER)]
Quantity = Annotated[int, Field(strict=True, gt=0, le=MAX_EXACT_INTEGER)]
Median = Annotated[float, Field(strict=True, gt=0, le=MAX_EXACT_INTEGER, allow_inf_nan=False)]


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: NonemptyText
    tanggal_jual: AwareDatetime
    freelancer_id: NonemptyText
    lokasi_penjualan: NonemptyText
    total_botol: Quantity

    @field_validator("tanggal_jual", mode="before")
    @classmethod
    def require_iso_timestamp(cls, value):
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("tanggal_jual must be an ISO 8601 timestamp with a UTC offset")
        return value


class History(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prior_orders: OrderCount
    prior_orders_at_location: OrderCount
    prior_location_median: Median | None

    @model_validator(mode="after")
    def validate_history(self):
        if self.prior_orders_at_location > self.prior_orders:
            raise ValueError("prior_orders_at_location cannot exceed prior_orders")
        has_enough_orders = self.prior_orders_at_location >= MIN_FL_LOC
        if has_enough_orders != (self.prior_location_median is not None):
            raise ValueError(f"prior_location_median must be numeric for {MIN_FL_LOC}+ prior orders at location, otherwise null")
        return self


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: Order
    history: History


class Reason(BaseModel):
    code: Literal[
        "ISOLATION_FOREST_ANOMALY", "NEW_LOCATION_FOR_FREELANCER", "RARE_LOCATION_FOR_FREELANCER",
    ]
    message: str


class ScoreResponse(BaseModel):
    transaction_id: str
    is_anomaly: bool
    reasons: list[Reason]
    model_version: str
    scoring_status: Literal["scored", "excluded_location", "no_training_reference"]
    model_score: float | None
    model_threshold: float
    location_median_cups: float | None
    prior_orders: int
    prior_orders_at_location: int
    prior_location_median: float | None
    prior_location_share: float | None
    location_history_sufficient: bool


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.artifact = load_artifact(os.environ.get("ANOMALY_MODEL_PATH", DEFAULT_MODEL_PATH))
    yield


app = FastAPI(title="Arloraka Coffee Isolation Forest", lifespan=lifespan)


@app.get("/health")
def health(request: Request):
    return {"status": "ok", "model_version": request.app.state.artifact["model_version"]}


@app.post("/score", response_model=ScoreResponse)
def score(payload: ScoreRequest, request: Request):
    return score_order(
        request.app.state.artifact, payload.order.model_dump(), payload.history.model_dump(),
    )
