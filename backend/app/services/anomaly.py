"""Isolation Forest anomaly scoring integration.

Calls the standalone scoring service (folder ``forest/``) via HTTP and maps its
response onto the ``Report`` model. The backend computes the freelancer's prior
sales history from the authoritative ``reports`` table, then the private FastAPI
service scores the new order.
"""

from __future__ import annotations

import logging
import statistics
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.report import Report

logger = logging.getLogger(__name__)

# Minimum prior orders at the same location required for a location median.
MIN_FL_LOC = 5


def _iso_with_offset(value: datetime) -> str:
    """Render a datetime as an ISO 8601 string with a UTC offset (forest requires offset)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


async def fetch_freelancer_history(
    db: AsyncSession,
    freelancer_id: int,
    order_date: datetime,
    current_report_id: int,
    location: str | None,
) -> dict[str, Any]:
    """Compute prior-orders history for a freelancer, excluding the current report.

    Applies the same business rules as the forest README: only reports with valid
    input fields (a sale location and a positive total) count, and history only
    includes reports strictly earlier than the current order's timestamp.
    """
    history_conditions = [
        Report.freelancer_id == freelancer_id,
        Report.report_date < order_date,
        Report.id != current_report_id,
        Report.sale_location.is_not(None),
        Report.total_bottles > 0,
    ]

    prior_orders = (
        await db.scalar(select(func.count(Report.id)).where(*history_conditions)) or 0
    )

    location_count_conditions = list(history_conditions)
    if location is not None:
        location_count_conditions.append(Report.sale_location == location)
    prior_orders_at_location = (
        await db.scalar(select(func.count(Report.id)).where(*location_count_conditions))
        or 0
    )

    prior_location_median: float | None = None
    if location is not None and prior_orders_at_location >= MIN_FL_LOC:
        bottles = (
            await db.scalars(
                select(Report.total_bottles)
                .where(*location_count_conditions)
                .order_by(Report.total_bottles)
            )
        ).all()
        if bottles:
            prior_location_median = float(
                statistics.median(int(b) for b in bottles)
            )

    return {
        "prior_orders": int(prior_orders),
        "prior_orders_at_location": int(prior_orders_at_location),
        "prior_location_median": prior_location_median,
    }


def _build_request_payload(report: Report, history: dict[str, Any]) -> dict[str, Any]:
    """Construct the JSON payload expected by ``POST /score``."""
    return {
        "order": {
            "transaction_id": report.source_transaction_id or f"RPT-{report.id}",
            "tanggal_jual": _iso_with_offset(report.report_date),
            "freelancer_id": f"FL-{report.freelancer_id}",
            "lokasi_penjualan": report.sale_location,
            "total_botol": int(report.total_bottles),
        },
        "history": history,
    }


def _map_score_to_report(report: Report, payload: dict[str, Any]) -> None:
    """Apply the scoring service response onto the report fields."""
    reasons = payload.get("reasons") or []
    report.is_flagged_anomaly = bool(payload.get("is_anomaly", False))
    report.anomaly_reasons = reasons
    report.scoring_status = payload.get("scoring_status")
    report.model_version = payload.get("model_version")
    report.model_score = payload.get("model_score")
    report.model_threshold = payload.get("model_threshold")


async def score_report(db: AsyncSession, report: Report) -> None:
    """Score a report against the Isolation Forest service.

    The service is best-effort: if the location is missing or the external service
    is unreachable, the report is left in a non-anomaly state with ``scoring_status``
    describing the outcome instead of raising.
    """
    if not report.sale_location:
        report.scoring_status = "no_location"
        report.is_flagged_anomaly = False
        report.anomaly_reasons = []
        return

    history = await fetch_freelancer_history(
        db=db,
        freelancer_id=report.freelancer_id,
        order_date=report.report_date,
        current_report_id=report.id,
        location=report.sale_location,
    )

    payload = _build_request_payload(report, history)
    url = f"{settings.anomaly_service_url.rstrip('/')}/score"

    try:
        async with httpx.AsyncClient(timeout=settings.anomaly_service_timeout) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            _map_score_to_report(report, response.json())
    except (httpx.HTTPError, ValueError) as exc:  # ValueError: invalid JSON body
        logger.warning(
            "Anomaly scoring failed for report %s (%s): %s",
            report.id,
            type(exc).__name__,
            exc,
        )
        report.scoring_status = "error"
        report.is_flagged_anomaly = False
        report.anomaly_reasons = []
