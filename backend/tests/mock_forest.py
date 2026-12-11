"""Mock Isolation Forest scoring service.

Meniru kontrak API dari folder ``forest/`` (``GET /health`` dan ``POST /score``)
supaya backend integration bisa diuji tanpa harus me-load ``anomaly_model.joblib``
(yang dilatih dengan scikit-learn 1.6.1, tidak kompatibel dengan Python 3.14 di
lingkungan ini).

Logika deteksi meniru perilaku forest yang sebenarnya:
  * ``excluded_location`` untuk ``Tempat Umum (Acara Umum)``
  * ``no_training_reference`` untuk lokasi yang tidak dikenal
  * anomali jika total botol ekstrem, lokasi baru (<5% riwayat), atau rare
"""

from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from pydantic import BaseModel, Field

MODEL_VERSION = "2.1.0-mock"
THRESHOLD = 0.5853791565956719
EXCLUDED = "Tempat Umum (Acara Umum)"
KNOWN_LOCS = {
    "Area Kampus",
    "Pasar Tradisional",
    "Perumahan",
    "Kantor",
    "Toko Kelontong",
}


class Order(BaseModel):
    transaction_id: str
    tanggal_jual: datetime
    freelancer_id: str
    lokasi_penjualan: str
    total_botol: int = Field(gt=0)


class History(BaseModel):
    prior_orders: int = Field(ge=0)
    prior_orders_at_location: int = Field(ge=0)
    prior_location_median: float | None = None


class ScoreRequest(BaseModel):
    order: Order
    history: History


class Reason(BaseModel):
    code: str
    message: str


class ScoreResponse(BaseModel):
    transaction_id: str
    is_anomaly: bool
    reasons: list[Reason]
    model_version: str
    scoring_status: str
    model_score: float | None
    model_threshold: float
    location_median_cups: float | None
    prior_orders: int
    prior_orders_at_location: int
    prior_location_median: float | None
    prior_location_share: float | None
    location_history_sufficient: bool


app = FastAPI(title="Mock Isolation Forest")


@app.get("/health")
def health():
    return {"status": "ok", "model_version": MODEL_VERSION}


@app.post("/score", response_model=ScoreResponse)
def score(payload: ScoreRequest):
    order = payload.order
    hist = payload.history
    loc = order.lokasi_penjualan
    reasons: list[Reason] = []

    if loc in EXCLUDED:
        status = "excluded_location"
        score_val: float | None = None
    elif loc not in KNOWN_LOCS:
        status = "no_training_reference"
        score_val = None
    else:
        status = "scored"
        # skor sintetik: tinggi jika total jauh dari median lokasi
        median = 6.0
        ratio = order.total_botol / median
        score_val = THRESHOLD + (ratio - 1) * 0.35
        if score_val >= THRESHOLD and order.total_botol >= 18:
            reasons.append(Reason(
                code="ISOLATION_FOREST_ANOMALY",
                message="The combination of quantity and sales history is unusual for the fitted model.",
            ))

    # Aturan riwayat lokasi (sama dengan forest: butuh >=20 prior orders)
    sufficient = hist.prior_orders >= 20
    if sufficient and loc not in EXCLUDED:
        share = hist.prior_orders_at_location / hist.prior_orders if hist.prior_orders else 0.0
        if hist.prior_orders_at_location == 0:
            reasons.append(Reason(
                code="NEW_LOCATION_FOR_FREELANCER",
                message=f"{loc} did not appear in this freelancer's earlier orders.",
            ))
        elif share < 0.05:
            reasons.append(Reason(
                code="RARE_LOCATION_FOR_FREELANCER",
                message=f"{loc} appeared in {hist.prior_orders_at_location} of {hist.prior_orders} earlier orders.",
            ))

    return ScoreResponse(
        transaction_id=order.transaction_id,
        is_anomaly=bool(reasons),
        reasons=reasons,
        model_version=MODEL_VERSION,
        scoring_status=status,
        model_score=round(score_val, 6) if score_val is not None else None,
        model_threshold=THRESHOLD,
        location_median_cups=6.0 if loc in KNOWN_LOCS else None,
        prior_orders=hist.prior_orders,
        prior_orders_at_location=hist.prior_orders_at_location,
        prior_location_median=hist.prior_location_median,
        prior_location_share=round(hist.prior_orders_at_location / hist.prior_orders, 6) if hist.prior_orders else None,
        location_history_sufficient=sufficient,
    )
