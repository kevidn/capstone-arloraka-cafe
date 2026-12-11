"""End-to-end test: Generative AI dashboard summary (LLM + fallback template).

Skenario:
  1. Seed data dashboard (produk, laporan approved/pending, 1 anomali).
  2. LLM belum dikonfigurasi  -> endpoint memakai fallback template.
  3. LLM dikonfigurasi ke mock LLM yang hidup -> endpoint memakai LLM.
  4. LLM diarahkan ke port mati -> endpoint fallback ke template (tidak error).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.report import Report

test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False}
)
TestSessionLocal = async_sessionmaker(
    bind=test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)

MOCK_LLM_URL = "http://127.0.0.1:8010/v1"


def section(title: str) -> None:
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def dump(label: str, data: dict) -> None:
    print(f"\n--- {label} ---")
    print(json.dumps(data, indent=2, default=str, ensure_ascii=False))


async def seed(ac: AsyncClient) -> tuple[str, int, list[int]]:
    """Buat akun, produk, dan laporan. Kembalikan (mgmt_token, product_id, report_ids)."""
    await ac.post("/api/v1/auth/register", json={
        "name": "Manajer Arloraka", "email": "mgmt@arloraka.co.id",
        "password": "Password123", "role": "management",
    })
    await ac.post("/api/v1/auth/register", json={
        "name": "Freelancer Satu", "email": "fl1@arloraka.co.id",
        "freelancer_code": "FL-01", "password": "Password123", "role": "freelancer",
    })
    await ac.post("/api/v1/auth/register", json={
        "name": "Freelancer Dua", "email": "fl2@arloraka.co.id",
        "freelancer_code": "FL-02", "password": "Password123", "role": "freelancer",
    })

    mgmt_token = (await ac.post("/api/v1/auth/login", json={
        "email": "mgmt@arloraka.co.id", "password": "Password123",
    })).json()["access_token"]
    fl1_token = (await ac.post("/api/v1/auth/login", json={
        "email": "fl1@arloraka.co.id", "password": "Password123",
    })).json()["access_token"]
    fl2_token = (await ac.post("/api/v1/auth/login", json={
        "email": "fl2@arloraka.co.id", "password": "Password123",
    })).json()["access_token"]

    p1 = (await ac.post("/api/v1/products", json={
        "product_code": "PRD-001", "name": "Kopi Susu Arloraka", "price": 15000,
    }, headers={"Authorization": f"Bearer {mgmt_token}"})).json()["id"]
    p2 = (await ac.post("/api/v1/products", json={
        "product_code": "PRD-002", "name": "Americano", "price": 12000,
    }, headers={"Authorization": f"Bearer {mgmt_token}"})).json()["id"]

    now = datetime.now(UTC)
    plans = [
        (fl1_token, "Area Kampus", p1, 20, 3),      # 3 bulan lalu
        (fl1_token, "Area Kampus", p1, 15, 2),      # 2 bulan lalu
        (fl2_token, "Area Kampus", p2, 25, 1),      # bulan lalu
        (fl2_token, "Area Kampus", p2, 10, 0),      # bulan ini (pending)
    ]
    report_ids: list[int] = []
    for token, loc, pid, qty, months_ago in plans:
        r = await ac.post("/api/v1/reports", json={
            "report_date": (now - timedelta(days=30 * months_ago)).isoformat(),
            "payment_method": "Cash",
            "sale_location": loc,
            "items": [{"product_id": pid, "quantity": qty}],
        }, headers={"Authorization": f"Bearer {token}"})
        report_ids.append(r.json()["id"])

    # Approve 3 laporan pertama
    for rid in report_ids[:3]:
        await ac.patch(f"/api/v1/reports/{rid}/verify", json={"status": "approved"},
                       headers={"Authorization": f"Bearer {mgmt_token}"})
    return mgmt_token, p1, report_ids


async def main() -> None:
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with TestSessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        section("1. Seed data dashboard")
        mgmt_token, product_id, report_ids = await seed(ac)

        # Tandai 1 laporan sebagai anomali AI (tanpa perlu forest service hidup)
        async with TestSessionLocal() as session:
            rep = (
                await session.execute(select(Report).where(Report.id == report_ids[0]))
            ).scalar_one()
            rep.is_flagged_anomaly = True
            rep.scoring_status = "scored"
            rep.anomaly_reasons = [
                {"code": "ISOLATION_FOREST_ANOMALY", "message": "contoh anomali"}
            ]
            rep.model_version = "2.1.0+test"
            await session.commit()
        print(f"laporan: {report_ids} (1 ditandai anomali)")

        section("2. LLM belum dikonfigurasi -> fallback TEMPLATE")
        settings.llm_api_key = ""
        settings.llm_base_url = ""
        settings.llm_model = ""
        r = await ac.get("/api/v1/dashboard/summary",
                         headers={"Authorization": f"Bearer {mgmt_token}"})
        dump("GET /dashboard/summary (template)", r.json())

        section("3. LLM dikonfigurasi ke mock -> memakai LLM")
        settings.llm_api_key = "test-key"
        settings.llm_base_url = MOCK_LLM_URL
        settings.llm_model = "mock-generative-model"
        r = await ac.get("/api/v1/dashboard/summary",
                         headers={"Authorization": f"Bearer {mgmt_token}"})
        dump("GET /dashboard/summary (llm)", r.json())

        section("4. LLM diarahkan ke port mati -> fallback TEMPLATE (tidak error)")
        settings.llm_base_url = "http://127.0.0.1:8099"
        r = await ac.get("/api/v1/dashboard/summary",
                         headers={"Authorization": f"Bearer {mgmt_token}"})
        body = r.json()
        dump("GET /dashboard/summary (fallback saat LLM mati)", {
            "status_code": r.status_code,
            "source": body["source"],
            "summary": body["summary"],
        })

        section("5. Filter periode (bulan berjalan)")
        settings.llm_api_key = ""
        now = datetime.now(UTC)
        r = await ac.get("/api/v1/dashboard/summary", params={
            "year": now.year, "month": now.month,
        }, headers={"Authorization": f"Bearer {mgmt_token}"})
        dump("GET /dashboard/summary?year&month (template)", r.json())

    app.dependency_overrides.clear()
    await test_engine.dispose()
    print("\nSelesai.")


if __name__ == "__main__":
    asyncio.run(main())
