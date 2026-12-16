"""Private AI endpoints called by the Arloraka Coffee application backend.

Exposes:
- GET  /health               : Liveness, Isolation Forest model version, and GenAI summary status.
- POST /score                : Isolation Forest anomaly scoring endpoint (`anomaly_model.py`).
- POST /summarize-dashboard  : Executive dashboard summary cards (`summary_engine.py` + Gemini API).
"""

from contextlib import asynccontextmanager
from datetime import date, datetime
import hmac
import logging
import os
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
import pandas as pd
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from anomaly_model import MIN_FL_LOC, load_artifact, score_order
from summary_engine import (
    DEFAULT_LOCATION_GROUPS,
    JAKARTA,
    SummaryTTLCache,
    build_period_metrics,
    summarize_metrics,
)

logger = logging.getLogger("arloraka.ai_service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

DEFAULT_MODEL_PATH = Path(__file__).with_name("anomaly_model.joblib")
MAX_EXACT_INTEGER = 2**53 - 1
NonemptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OrderCount = Annotated[int, Field(strict=True, ge=0, le=MAX_EXACT_INTEGER)]
Quantity = Annotated[int, Field(strict=True, gt=0, le=MAX_EXACT_INTEGER)]
Median = Annotated[float, Field(strict=True, gt=0, le=MAX_EXACT_INTEGER, allow_inf_nan=False)]

SUMMARY_CACHE = SummaryTTLCache(
    max_entries=int(os.getenv("SUMMARY_CACHE_MAX_ENTRIES", "128")),
    ttl_seconds=int(os.getenv("SUMMARY_CACHE_TTL_SECONDS", "900")),
)


def verify_internal_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    """Enforce X-API-Key only when AI_API_KEY is configured in environment."""
    expected_key = (os.getenv("AI_API_KEY") or "").strip()
    if not expected_key:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key.strip(), expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


# ---------------------------------------------------------------------------
# Isolation Forest Anomaly Detection Schemas (preserved verbatim from ZIP)
# ---------------------------------------------------------------------------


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
            raise ValueError(
                f"prior_location_median must be numeric for {MIN_FL_LOC}+ prior orders at location, otherwise null"
            )
        return self


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: Order
    history: History


class Reason(BaseModel):
    code: Literal[
        "ISOLATION_FOREST_ANOMALY",
        "NEW_LOCATION_FOR_FREELANCER",
        "RARE_LOCATION_FOR_FREELANCER",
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


# ---------------------------------------------------------------------------
# GenAI Executive Dashboard Summary Schemas (`summary_engine.py`)
# ---------------------------------------------------------------------------


class PeriodAggregateBlock(BaseModel):
    mulai: str
    sampai: str
    jumlah_laporan: int = Field(ge=0)
    omzet_rp: int = Field(ge=0)
    total_botol: int = Field(ge=0)
    estimasi_komisi_rp: int = Field(ge=0)


class LocationComparisonBlock(BaseModel):
    pekan_laporan: PeriodAggregateBlock
    pekan_pembanding: PeriodAggregateBlock


class AggregateSummaryInput(BaseModel):
    """Pre-aggregated numerical payload from Backend/PostgreSQL (zero PII)."""

    role: Literal["manajemen", "freelancer"] = "manajemen"
    jenis_periode: Literal["mingguan", "bulanan"] = "mingguan"
    zona_waktu: str = "Asia/Jakarta"
    data_simulasi: bool = False
    pekan_laporan: PeriodAggregateBlock
    pekan_pembanding: PeriodAggregateBlock
    perubahan_omzet_persen: Optional[float] = None
    perubahan_botol: int = 0
    laporan_menunggu_verifikasi: int = Field(default=0, ge=0)
    laporan_perlu_revisi: int = Field(default=0, ge=0)
    laporan_janggal_pending: int = Field(default=0, ge=0)
    perbandingan_lokasi: Optional[dict[str, LocationComparisonBlock]] = None


class TransactionRowInput(BaseModel):
    transaction_id: str
    tanggal_jual: str
    status_verifikasi: str = "Verified"
    omzet_penjualan: int = Field(ge=0)
    total_botol: int = Field(ge=0)
    lokasi_penjualan: Optional[str] = None
    freelancer_id: Optional[str] = None


class SummarizeDashboardRequest(BaseModel):
    """Accepts either pre-computed `agregat` from PostgreSQL OR `transaksi` rows."""

    role: Literal["manajemen", "freelancer"] = "manajemen"
    jenis_periode: Literal["mingguan", "bulanan"] = "mingguan"
    freelancer_id: Optional[str] = None
    as_of_date: Optional[str] = None
    coverage: Optional[tuple[str, str]] = None
    simulation: bool = False
    flagged_anomaly_count: int = Field(default=0, ge=0)
    use_gemini: bool = True
    agregat: Optional[AggregateSummaryInput] = None
    transaksi: Optional[list[TransactionRowInput]] = None


class SummaryCardsOutput(BaseModel):
    headline: str
    highlight: list[str]
    action_item: str


class SummaryPeriodMeta(BaseModel):
    mulai: str
    sampai: str
    zona_waktu: str
    data_simulasi: bool


class SummarizeDashboardResponse(BaseModel):
    source: Literal["gemini", "fallback"]
    cached: bool
    role: Literal["manajemen", "freelancer"]
    jenis_periode: Literal["mingguan", "bulanan"]
    periode: SummaryPeriodMeta
    cards: SummaryCardsOutput
    fallback_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# FastAPI Application & Endpoints
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    model_path = Path(os.environ.get("ANOMALY_MODEL_PATH", DEFAULT_MODEL_PATH))
    if not model_path.exists():
        alt_path = Path(__file__).parent / "artifacts" / "anomaly_model.joblib"
        if alt_path.exists():
            model_path = alt_path
    app.state.artifact = load_artifact(model_path)
    yield


app = FastAPI(
    title="Arloraka Coffee AI Service",
    version="2.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health(request: Request) -> dict[str, Any]:
    artifact = getattr(request.app.state, "artifact", None)
    return {
        "status": "ok",
        "model_version": artifact["model_version"] if artifact else None,
        "gemini_configured": bool((os.getenv("GEMINI_API_KEY") or "").strip()),
        "summary_cache_entries": len(SUMMARY_CACHE),
    }


@app.post("/score", response_model=ScoreResponse)
def score(
    payload: ScoreRequest,
    request: Request,
    _: None = Depends(verify_internal_api_key),
):
    return score_order(
        request.app.state.artifact,
        payload.order.model_dump(),
        payload.history.model_dump(),
    )


@app.post("/summarize-dashboard", response_model=SummarizeDashboardResponse)
def summarize_dashboard(
    payload: SummarizeDashboardRequest,
    _: None = Depends(verify_internal_api_key),
) -> dict[str, Any]:
    if payload.agregat is None and not payload.transaksi:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Wajib menyertakan salah satu dari 'agregat' atau 'transaksi'.",
        )

    try:
        if payload.agregat is not None:
            metrics = payload.agregat.model_dump()
            metrics["role"] = payload.role
            metrics["jenis_periode"] = payload.jenis_periode
        else:
            as_of = (
                date.fromisoformat(payload.as_of_date)
                if payload.as_of_date
                else datetime.now(JAKARTA).date()
            )
            df = pd.DataFrame([row.model_dump() for row in payload.transaksi or []])
            metrics = build_period_metrics(
                sales=df,
                as_of=as_of,
                period_type=payload.jenis_periode,
                role=payload.role,
                freelancer_id=payload.freelancer_id,
                coverage=payload.coverage,
                location_groups=DEFAULT_LOCATION_GROUPS,
                simulation=payload.simulation,
                flagged_anomaly_count=payload.flagged_anomaly_count,
            )

        timeout_sec = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "4.0"))
        result = summarize_metrics(
            metrics=metrics,
            use_gemini=payload.use_gemini,
            timeout_seconds=timeout_sec,
            cache=SUMMARY_CACHE,
        )
        logger.info(
            "Dashboard summary generated | role=%s period=%s source=%s cached=%s",
            result["role"],
            result["jenis_periode"],
            result["source"],
            result["cached"],
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
