"""Automated pytest suite for Arloraka Coffee AI Service (/health, /score, /summarize-dashboard)."""

from datetime import date, timedelta
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import joblib
import pandas as pd
import pytest
from sklearn.ensemble import IsolationForest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import anomaly_model  # noqa: E402
import api  # noqa: E402
from summary_engine import (  # noqa: E402
    DEFAULT_LOCATION_GROUPS,
    build_period_metrics,
    card_facts,
    compute_totals,
    render_cards,
    summarize_metrics,
    week_bounds,
)


def _build_dummy_artifact(path: Path) -> Path:
    train = pd.DataFrame(
        [
            ("T1", "2026-10-01T08:00:00+07:00", "FL-01", "Area Perkantoran", 12, 0, "normal"),
            ("T2", "2026-10-02T09:00:00+07:00", "FL-01", "Area Perkantoran", 14, 0, "normal"),
            ("T3", "2026-10-03T10:00:00+07:00", "FL-01", "Area Kampus", 18, 0, "normal"),
            ("T4", "2026-10-04T11:00:00+07:00", "FL-01", "Area Kampus", 20, 0, "normal"),
            ("T5", "2026-10-05T12:00:00+07:00", "FL-02", "Penjualan Langsung", 10, 0, "normal"),
            ("T6", "2026-10-06T13:00:00+07:00", "FL-02", "Penjualan Langsung", 11, 0, "normal"),
        ],
        columns=[
            "transaction_id",
            "tanggal_jual",
            "freelancer_id",
            "lokasi_penjualan",
            "total_botol",
            "is_anomaly",
            "anomaly_type",
        ],
    )
    train["tanggal_jual"] = pd.to_datetime(train["tanggal_jual"], utc=True)
    hist = anomaly_model.add_history(train)
    refs = anomaly_model.fit_references(hist)
    feats = anomaly_model.make_features(hist, refs)
    pipe = anomaly_model.fit_pipeline(IsolationForest(random_state=42), feats)
    artifact = {
        "artifact_schema": anomaly_model.ARTIFACT_SCHEMA,
        "model_version": "test-2.1.0",
        "references": refs,
        "pipeline": pipe,
        "threshold": 0.65,
    }
    joblib.dump(artifact, path)
    return path


def _sample_transactions(as_of: date) -> pd.DataFrame:
    prev_start, rep_start, cur_start = week_bounds(as_of)
    rows = [
        ("TRX-001", f"{prev_start.isoformat()}T09:00:00+07:00", "FL-001", 100_005, 10, "Area Perkantoran", "Verified"),
        ("TRX-002", f"{(rep_start - timedelta(days=1)).isoformat()}T10:00:00+07:00", "FL-002", 89_995, 9, "Car Free Day", "Verified"),
        ("TRX-003", f"{rep_start.isoformat()}T11:00:00+07:00", "FL-001", 140_005, 14, "Area Kampus", "Verified"),
        ("TRX-004", f"{(cur_start - timedelta(days=1)).isoformat()}T12:00:00+07:00", "FL-002", 89_995, 9, "Event Komunitas", "Verified"),
        ("TRX-005", f"{rep_start.isoformat()}T13:00:00+07:00", "FL-001", 990_000, 99, "Penjualan Langsung", "Pending"),
        ("TRX-006", f"{rep_start.isoformat()}T14:00:00+07:00", "FL-001", 45_000, 3, "Area Perkantoran", "Revisi"),
        ("TRX-007", f"{cur_start.isoformat()}T15:00:00+07:00", "FL-001", 880_000, 88, "Penjualan Langsung", "Verified"),
    ]
    return pd.DataFrame(
        rows,
        columns=[
            "transaction_id",
            "tanggal_jual",
            "freelancer_id",
            "omzet_penjualan",
            "total_botol",
            "lokasi_penjualan",
            "status_verifikasi",
        ],
    )


def test_commission_rounds_up_per_report() -> None:
    df = pd.DataFrame({"omzet_penjualan": [100_005, 89_995], "total_botol": [10, 9]})
    res = compute_totals(df)
    assert res["omzet_rp"] == 190_000
    assert res["estimasi_komisi_rp"] == 19_001


def test_management_and_freelancer_metrics() -> None:
    as_of = date(2026, 12, 15)
    df = _sample_transactions(as_of)
    m_mgmt = build_period_metrics(
        df,
        as_of=as_of,
        period_type="mingguan",
        role="manajemen",
        location_groups=DEFAULT_LOCATION_GROUPS,
        flagged_anomaly_count=1,
    )
    assert m_mgmt["pekan_laporan"]["omzet_rp"] == 230_000
    assert m_mgmt["perubahan_omzet_persen"] == 21.1
    assert m_mgmt["laporan_janggal_pending"] == 1

    m_fl = build_period_metrics(
        df,
        as_of=as_of,
        period_type="mingguan",
        role="freelancer",
        freelancer_id="FL-001",
    )
    assert m_fl["pekan_laporan"]["omzet_rp"] == 140_005
    assert m_fl["laporan_perlu_revisi"] == 1
    assert m_fl["perbandingan_lokasi"] is None


def test_placeholder_validation_blocks_hallucinated_numbers() -> None:
    as_of = date(2026, 12, 15)
    metrics = build_period_metrics(_sample_transactions(as_of), as_of=as_of)
    facts = card_facts(metrics)

    with pytest.raises(ValueError):
        render_cards(
            {
                "headline": "Pada pekan laporan, [[OMZET]].",
                "highlight": ["[[BOTOL]].", "[[KOMISI]].", "[[LOKASI]]."],
                "action_item": "Targetkan omzet Rp500.000 pada pekan berikutnya.",
            },
            facts,
        )


def test_unified_fastapi_health_score_and_summarize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact_file = _build_dummy_artifact(tmp_path / "anomaly_model.joblib")
    monkeypatch.setenv("ANOMALY_MODEL_PATH", str(artifact_file))
    monkeypatch.delenv("AI_API_KEY", raising=False)
    api.SUMMARY_CACHE.clear()

    with TestClient(api.app) as client:
        # 1. /health preserves model_version + exposes GenAI summary status
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["model_version"] == "test-2.1.0"

        # 2. /score preserves exact ScoreRequest / ScoreResponse contract
        score_res = client.post(
            "/score",
            json={
                "order": {
                    "transaction_id": "TRX-900",
                    "tanggal_jual": "2026-12-10T09:30:00+07:00",
                    "freelancer_id": "FL-01",
                    "lokasi_penjualan": "Area Perkantoran",
                    "total_botol": 13,
                },
                "history": {
                    "prior_orders": 6,
                    "prior_orders_at_location": 5,
                    "prior_location_median": 13.0,
                },
            },
        )
        assert score_res.status_code == 200
        s_body = score_res.json()
        assert s_body["transaction_id"] == "TRX-900"
        assert s_body["scoring_status"] == "scored"
        assert s_body["model_version"] == "test-2.1.0"

        # 3. /summarize-dashboard works + caches repeat requests
        sum_payload = {
            "role": "manajemen",
            "jenis_periode": "mingguan",
            "use_gemini": False,
            "agregat": {
                "pekan_laporan": {
                    "mulai": "2026-12-07",
                    "sampai": "2026-12-13",
                    "jumlah_laporan": 2,
                    "omzet_rp": 230000,
                    "total_botol": 23,
                    "estimasi_komisi_rp": 23001,
                },
                "pekan_pembanding": {
                    "mulai": "2026-11-30",
                    "sampai": "2026-12-06",
                    "jumlah_laporan": 2,
                    "omzet_rp": 190000,
                    "total_botol": 19,
                    "estimasi_komisi_rp": 19001,
                },
                "perubahan_omzet_persen": 21.1,
                "perubahan_botol": 4,
            },
        }
        r1 = client.post("/summarize-dashboard", json=sum_payload)
        assert r1.status_code == 200
        assert r1.json()["source"] == "fallback"
        assert r1.json()["cached"] is False
        assert "Rp230.000" in r1.json()["cards"]["headline"]

        r2 = client.post("/summarize-dashboard", json=sum_payload)
        assert r2.status_code == 200
        assert r2.json()["cached"] is True
